# Trellis Cam: prototype test plan (Pi 5 + Camera Module 3 Wide)

This plan is how the team checks Trellis Cam on real hardware for the first time. Until now, everything has run only on Windows, with the mock camera, synthetic frames and fake system commands (README.md, *Status*). Each test has an ID, a procedure, a measurable PASS criterion, what to record, and where to look if it fails. Record results in [`results_template.csv`](results_template.csv), with one row per test ID (copy it per test round; the `notes` column is pre-filled with must-pass / optional / N/A hints).

Conventions:
- `$` = a command on the Pi (SSH). `PS>` = PowerShell on the Windows laptop. **Bold** = a label in the web UI.
- `USER` = the Pi user name you chose in Imager (replace it in every command). `<pi>` = `trellis-01.local` (lab Wi-Fi) or `10.42.0.1` (hotspot).
- **Camera lock:** the `trellis-cam` service holds the camera. Before any `rpicam-*` command or Picamera2 snippet, run `$ sudo systemctl stop trellis-cam`, and afterwards run `$ sudo systemctl start trellis-cam`.
- **Software under test:** frame averaging, RAW/DNG capture, auto-adjust, USB plug-and-play storage and the setup and calibration wizards were added after the first draft of this plan. Record the commit under test (or the code hash, see 1.2) and test them against it.
- **API shortcuts** used in some tests (same effect as the UI; the request blocks until the photo is saved):
  - `curl -s -X POST http://localhost/api/capture`: **Capture now**.
  - `curl -s -X POST -H 'Content-Type: application/json' -d '{"camera":{"averaging":{"frames":4}}}' http://localhost/api/config`: change one setting. The patch is merged into the config, and the change is logged to `events.csv`.

---

## 1. Scope, configuration, roles, equipment

### 1.1 Scope

**In scope:** one prototype unit:

| Item | Part |
|---|---|
| Computer | Raspberry Pi 5, **1 GB** |
| Camera | Camera Module 3 **Wide** (IMX708, 102° × 67°), mounted rotated 180° (software flips both axes) |
| Case | Bio case `hardware/case/body_wide_fold200_usb_bio.stl` + `lid_wide_fold200_usb_bio.stl` (PETG): folded 200 mm cable, USB-A stick opening, logo on the side, `cooling = passive`, `pwr_button = pin`, back GoPro mount (`mount_pos = back`, `mount_hole_h = 13`; thumb screw finger-tight + ¼ turn) |
| Cable | Official Standard–Mini **200 mm** 22→15-pin (SC1892), folded in a Z inside the case (`cable = "fold"`, `cable_len = 200`), same-side contacts assumed |
| Power | Official **15 W** USB-C PSU (5.1 V 3 A) |
| Storage | 128 GB high-endurance microSD (SanDisk High Endurance SDSQQNR-128G) for the OS; photos on a **SanDisk Ultra Fit 256 GB** USB stick (plug-and-play, `storage.usb.enabled: true` by default) |
| Labels | Bio strip label (58 × 15 mm, lid top) + hang tag (`hardware/label`, `--layout bio`); no password or PIN on either |
| Cooling | Passive stick-on heatsink, ≤ 10 mm tall |
| Clock | Optional official RTC battery (ML-2020 rechargeable) on J5 |
| Scene | Tray of ~20 seedlings, top-down. Wide at 30–40 cm (typical); also 1 m and, if possible, 2 m (supported range 0.35–2 m; expected values in [MOUNTING_DISTANCE.md](../research/MOUNTING_DISTANCE.md)) |

**Software:** `device/trellis_cam` (capture service, web UI, calibration, exposure/focus checks, dark-skip, event log, averaging, RAW, auto-adjust, USB stick storage, setup wizard `/setup`, calibration wizard `/calibrate`), `device/ble`, `device/install.sh`, `hotspot.sh`, `diagnose.sh`, `usb_storage.sh`, `desktop/trellis_render`, `desktop/trellis_dashboard`, `desktop/trellis_calib`, `desktop/trellis_segment` (colour backend in `.venv`, SAM 3.1 in `.venv-sam`).

**Out of scope (later plans):** HQ Camera + 2.8–12 mm lens and the HQ case (`hardware/case/hq/`), the Pi Zero 2 W build, the Active Cooler variant (unless Phase 6 calls for it), AI HAT and the other items in `docs/ideas/PI5_FEATURES.md`. Tests that only make sense with the HQ are kept as `N/A` placeholders so they aren't forgotten.

### 1.2 Prototype configuration record

Fill this in once at the start, and again whenever something changes (OS update, software update, reprint, other cable). Each results row has a `config` column; use a short tag such as `P1-a` that points to a block here.

| Field | How to get it | Value |
|---|---|---|
| Config tag | — | `P1-a` |
| Pi 5 serial / revision | `$ cat /proc/device-tree/serial-number; echo; cat /proc/device-tree/model; echo; grep Revision /proc/cpuinfo` | |
| RAM (MemTotal) | `$ grep MemTotal /proc/meminfo` | |
| EEPROM / firmware | `$ sudo rpi-eeprom-update; vcgencmd version` | |
| Camera module | Label on the camera + `rpicam-hello --list-cameras` (model, sensor modes) | |
| OS image | Imager entry + image date; `$ cat /etc/os-release; cat /etc/rpi-issue` | |
| Kernel | `$ uname -a` | |
| libcamera / Picamera2 | `$ dpkg -l \| grep -E 'libcamera\|picamera2\|rpicam'` | |
| Python | `$ python3 --version` | |
| Trellis software | `$ git -C ~/trellis-plant-cam rev-parse --short HEAD` (git clone), else `$ find /opt/trellis-cam -name '*.py' \| sort \| xargs sha256sum \| sha256sum` + the version on **Status → Version** | |
| Laptop repo commit | `PS> git rev-parse --short HEAD` (or the date of the copy) | |
| Case print | Printer, slicer, filament brand/colour, layer height, perimeters, infill, print date | |
| Cable | Brand, length, contact sides (INC-04) | |
| PSU | Model, rating on the label | |
| microSD | Brand, model, capacity, H2testw/f3 result (INC-02) | |
| USB stick(s) | Brand, model, capacity, file system, volume label (or none) for each stick used in Phase 11 | |
| Heatsink | Brand, height | |
| RTC battery | Fitted yes/no | |
| Phones | iPhone model + iOS version; Android model + Android version + vendor skin; nRF Connect version | |
| Desktop | Windows version, Python version, ffmpeg (`imageio-ffmpeg`) version, browsers + versions | |

### 1.3 Roles

| Role | Who | Responsibilities |
|---|---|---|
| Test lead | | Owns this plan, schedules phases, signs off exit criteria, runs the decision meeting (section 3.2) |
| Hardware tester | | Phase 0, 1, the mechanical parts of 5 and 6, mounting in Phase 7 |
| Software tester | | Phases 2, 3, 4, 5, 9, issue triage |
| Field user (not on the dev team) | | Phase 10 (follows the docs literally), plus phone tests in Phase 4 |
| Plant owner | | Seedling tray, grow-light schedule, watering log (Phases 7 and 8) |

One person can hold several roles. The field user should be someone who hasn't read the code.

### 1.4 Equipment

| Item | Used in |
|---|---|
| Phones: one **iPhone** (current iOS) and one **Android** (preferably Samsung or another vendor skin, plus a Pixel if available) | 4, 7, 10 |
| nRF Connect for Mobile (Nordic) on both phones; Chrome on Android | 4 |
| Windows laptop with the repo, the desktop venv (`desktop/requirements.txt`), Chrome + Edge or Firefox, darktable or RawTherapee, H2testw, an SSH client (built into Windows) | all |
| USB-C power meter (inline, shows V/A/W), if available | 0, 5, 6 |
| Digital calipers (0.01 mm), steel ruler, feeler gauges | 0, 1, 7 |
| Room thermometer (± 0.5 °C), ideally a logger | 6, 8 |
| Printed targets from `docs/calibration/`: `checkerboard_9x6_25mm_A4.svg`, `scale_bars_120mm_A4.svg`, printed at 100 % on matte paper, mounted flat, **measured** with the steel ruler (TARGETS.md) | 3, 7 |
| Colour card: Calibrite ColorChecker Classic Mini, or at least a plain red object, a plain blue object and an 18 % grey card | 3, 7 |
| Stopwatch (phone) | 3, 4, 5 |
| Paper clip (power button), fine tweezers, spudger | 1, 5 |
| 2–3 different GoPro-style mounts (official clamp, a generic 3-prong arm, a suction or tripod adapter) + M5 thumb screws | 1, 7 |
| Rigid stand/boom for 30 cm, 40 cm and 1 m above the tray; phone spirit-level app | 7 |
| Grow lights on a timer; humidity dome; spray bottle | 7, 8 |
| Spare microSD (for Phase 10 on a fresh card) and a spare 200 mm cable; a ~6 mm round former (drill shank or pencil) and a torch for the cable fold | 1, 10 |
| Optional: a heated room, or a box with a lamp, to reach ~30 °C ambient | 6 |
| USB sticks: the SanDisk Ultra Fit 256 GB, plus a second stick of a different size (e.g. 32–128 GB), both **unlabelled** (no volume name); a small nearly-full stick (or one filled with dummy files) for the full alert | 11 |
| Phone with **nRF Connect** for reading the BLE Status characteristic | 11 |
| Desktop: `.venv-sam` with SAM 3.1/SAM 3 weights (Hugging Face access granted and `hf auth login` done by the user), an NVIDIA GPU if available; an annotation tool (CVAT, Labelme or GIMP) | 9 |
| Printed bio labels (strip + hang tag) on the label printer or A4 sheet | 1 |

### 1.5 Effort estimate

| Phase | Tests | Hands-on | Elapsed (incl. unattended) |
|---|---|---|---|
| 0 Incoming inspection | 5 | 2 h | 4 h (H2testw on 128 GB runs 2–3 h) |
| 1 Print & fit | 22 | 8–10 h | 2 days (≈ 10–14 h print time, plus a reprint if a fit fails) |
| 2 Bring-up | 9 | 3 h | ½ day |
| 3 Camera & image pipeline | 18 | 9–11 h | 1½ days |
| 4 Networking & access | 15 | 6 h | 1 day |
| 5 Time & power | 8 | 5 h | 1 day + 1 night |
| 6 Thermal | 5 | 3 h | ½ day (logging runs unattended) |
| 7 Imaging the seedling tray | 10 | 6 h | 2 days (incl. one night and a 24 h dry run) |
| 8 Soak test | 8 | 3–4 h (≈ 20 min/day) | 7 days |
| 9 Desktop pipeline | 11 | 8 h (incl. ~2 h hand annotation) | 1½ days |
| 10 Documentation check | 5 | 4 h | ½ day |
| 11 USB stick storage | 5 | 4 h | 1 day |
| 12 Measurement calibration wizard | 4 | 3 h | ½ day |
| **Total** | **125** | **≈ 62–68 h (≈ 8–9 person-days)** | **≈ 3 weeks** calendar, with the soak test the long pole |

Phases 0–2 are sequential. Phase 3, 4, 5, 11 and 12 can be interleaved (Phase 12 needs the final height from Phase 7). Start Phase 8 as soon as Phase 7 has fixed the height, interval and thresholds; do Phase 9 and 10 during the soak, on the data collected so far.

---

## 2. Tests

Every test has: **Purpose · Pre(conditions) · Steps · PASS · Record · If it fails →**. A FAIL in a test marked **★** (must-pass, section 3.1) blocks the prototype sign-off.

### Phase 0: Incoming inspection

#### INC-01 Parts match the BOM
- **Purpose:** catch wrong variants before assembly (NoIR vs normal, standard vs Wide, 15→15 cable, primary cell).
- **Pre:** all parts from `hardware/ORDERING.md` delivered.
- **Steps:**
  1. Tick off every line of `hardware/BOM.md` (minimal build + optional parts ordered).
  2. Check specifically: Pi 5 **1 GB** (label on the box/board); camera label **"Camera Module 3 Wide"** (not NoIR: NoIR boards are marked, and the lens has no IR filter); cable has **one narrow (22-pin, 0.5 mm) and one wide (15-pin, 1 mm) end**, ~200 mm (official Standard–Mini SC1892); RTC battery is the official **rechargeable ML-2020** with a JST plug (never a CR2032); screws M2 × 5, M2.5 × 6, **3 ×** M3 × 8 ISO 7380, M5 thumb screw (try a M5 nut; it must **not** be 1/4"-20); heat-set inserts M2/M2.5/M3 sized for the case (`m*_insert_d`).
- **PASS:** every BOM item present and the variant matches. Spares noted.
- **Record:** part numbers, shop, lot/date codes; photo of all parts.
- **If it fails →** `hardware/BOM.md` §9 "Things I couldn't verify"; reorder.

#### INC-02 microSD card genuine, full capacity and fast enough ★
- **Purpose:** fake or failing cards are the most common cause of corrupt data.
- **Steps:**
  1. `PS>` run **H2testw** on the empty card ("all available space", write + verify). On Linux/macOS use `f3write /media/card && f3read /media/card`.
  2. Note the write and read speeds it reports.
- **PASS:** 0 errors; capacity ≥ 115 GB usable (128 GB card); write ≥ 10 MB/s, read ≥ 40 MB/s.
- **Record:** capacity, write/read MB/s, duration.
- **If it fails →** return the card; TROUBLESHOOTING.md §8.3.

#### INC-03 Power supply rating and plug
- **Purpose:** the BOM uses the 15 W PSU. Its overmould (12 × 8.25 mm, from the Raspberry Pi product brief) leaves only 0.25 mm in the case's 13.5 × 8.5 mm USB-C cutout (BOM §1a), so measure the real plug.
- **Steps:**
  1. Read the label: 5.1 V, 3.0 A (15.3 W), USB-C, official Raspberry Pi.
  2. Measure the plug overmold with calipers (width × thickness × length).
  3. With the USB-C power meter: no-load output voltage.
- **PASS:** label ≥ 5.1 V 3 A; overmold ≤ 13 × 8.3 mm (the case cutout is 13.5 × 8.5 mm); no-load voltage 5.0–5.25 V.
- **Record:** label values, overmold dimensions, voltage.
- **If it fails →** FIT-08; `hardware/case/README.md` "Bill of materials" (power line).

#### INC-04 Camera cable contact sides
- **Purpose:** open issue 1. The case assumes a **same-side** cable (contacts on the same face at both ends).
- **Steps:** lay the 200 mm cable (and the spare) flat and look at both ends. Note on which face the exposed contacts are at each end. Photograph both ends against a ruler.
- **PASS:** information recorded (the functional verdict is FIT-16 + BRG-04).
- **Record:** "same-side" or "opposite-side", measured length.
- **If it fails →** n/a (information only).

#### INC-05 Measure the real Pi 5 against the case's assumed dimensions
- **Purpose:** the case model contains many **assumed** values (`hardware/case/README.md`, "Dimensions: verified vs assumed"). Measuring them before the first print explains fit problems later.
- **Steps:** with calipers, from the board edges as defined in the README (`bx` from the microSD end, `by` from the USB-C edge), measure:

  | Item | Assumed (parameter) | Measured |
  |---|---|---|
  | microSD centre from the USB-C edge | 29.2 mm (`sd_by`) | |
  | Card tail past the PCB edge (card inserted) | 2.5 mm (`sd_protrude`) | |
  | Power button plunger centre above the PCB; protrusion past the edge | 1.75 mm; 0.6 mm (`btn_cz`, `btn_protrude`) | |
  | Power button / STAT LED distance from the USB-C edge | 18.4 / 13.3 mm (verified, check anyway) | |
  | USB-C centre height above the PCB | 1.6 mm (`usbc_cz`) | |
  | CAM/DISP connector nearer Ethernet: centre position, height | bx 55.0, by 8.35; 4.1 mm (`mipi_*`) | |
  | **Flap side** of that connector (toward HDMI or toward Ethernet?) | HDMI side → contacts face the Ethernet jack | |
  | Tallest stack (USB) above the PCB | 16 mm (`eth_h`) | |
  | PCB thickness; tallest back-side part | 1.6; 3 mm (`pi_t`, `pi_back_h`) | |
  | Heatsink height | ≤ 10 mm (`hs_h`) | |
  | RTC battery Ø × thickness incl. pad; lead length | Ø20 × 2.5 mm; ≥ 8 mm reach (`bat_d`, `bat_t`) | |
  | Camera lens nose OD (Wide) | 8.0 mm (`nose_d`) | |
- **PASS:** each value within ± 0.5 mm of the assumption (heights ± 0.3 mm); flap on the HDMI side.
- **Record:** every measured value. Any deviation becomes an issue against `hardware/case/trellis_case.scad`.
- **If it fails →** adjust the parameter in `trellis_case.scad` and re-export before printing (case README "Parameters").

### Phase 1: Print & fit

#### FIT-01 Print both parts
- **Pre:** `body_wide_fold200_usb_bio.stl`, `lid_wide_fold200_usb_bio.stl`; PETG, 0.2 mm layers, 3–4 perimeters, 25–30 % infill, no supports, 3–5 mm brim on the body (case README "Printing"). Body front face down; lid top down.
- **Steps:** print; remove the brim; inspect bridges (microSD slot 13 mm bridge, floor slots), the 45° lens cone, the teardrop standoffs, the GoPro fingers; measure the overall size and check flatness of the floor and front face on glass.
- **PASS:** no failed bridges or layer splits; warp ≤ 0.3 mm over the front face; lid and body nest by hand.
- **Record:** print time, mass, slicer settings, photos of defects.
- **If it fails →** case README "Printing"; TROUBLESHOOTING.md §11.

#### FIT-02 Heat-set inserts
- **Steps:** iron at ~230 °C; 4 × M2 (camera bosses), 4 × M2.5 (Pi standoffs, horizontal), 3 × M3 (lid blocks). Let it cool, then screw each screw in and out twice.
- **PASS:** all 11 flush (± 0.2 mm) and perpendicular; no insert spins or pulls out at hand torque; no boss cracked.
- **Record:** problems per insert.
- **If it fails →** TROUBLESHOOTING.md §11.4; `*_fix = "selftap"` variant.

#### FIT-03 Pi on the standoffs
- **Steps:** BUILD.md §3.5 step 4. Fit the heatsink first (FIT-13). Fasten 4 × M2.5 × 6.
- **PASS:** all four holes line up without bending the board; the board doesn't rock; no back-side part touches the lid wall (look along the 8 mm gap).
- **Record:** misalignment in mm, if any.
- **If it fails →** case README assumed `pi_standoff_h`, standoff positions.

#### FIT-04 Camera on the bosses
- **Steps:** peel the lens film (BUILD.md §3.3). Fit the 15-pin end of the cable first (contacts toward the camera PCB). Slide the camera in from behind between the cage fences, connector edge **up**, lens through the bore; 4 × M2 × 5, snug only.
- **PASS:** lens centred in the bore with visible clearance all round (no rubbing); PCB flat (no visible bow); the Wide's lens tip doesn't protrude past the front face or the window pocket.
- **Record:** clearance estimate; photo from the front.
- **If it fails →** `nose_d`, `cam_variant = "wide"` in the .scad.

#### FIT-05 Ribbon: contact orientation on the Pi 5 and the 38 mm cable (stub alternative)
- **Result:** `N/A` for the prototype build, which uses the folded 200 mm cable (FIT-15–FIT-17). Run it only if a unit is built with the 38 mm stub and `body_wide.stl` / `lid_wide.stl`.
- **Purpose:** open issues 1 and 2 (`hardware/case/README.md`). The contact side at the Pi 5 connector, and whether the Zero stub cable works on a Pi 5, have never been checked.
- **Steps:**
  1. Lid upside down, Pi fastened, case **open**. Lift the flap of the CAM/DISP connector nearer the Ethernet jack.
  2. Insert the 22-pin end with the contacts **facing away from the flap** (expected: toward the Ethernet jack). Close the flap.
  3. Check that the cable can make **one** 90° bend down into the camera with the camera's contacts facing its PCB, **without a twist or a fold**.
  4. Run BRG-04 (camera detection) in this state before closing the case.
  5. Close the case (FIT-06) and repeat BRG-04 and one capture.
- **PASS:** cable fits without a twist; camera detected before **and** after closing; no visible crease; slack loop stays clear of the heatsink.
- **Record:** which face the contacts face at each connector; whether same-side or opposite-side was needed; photo of the bend.
- **If it fails →** reverse/reseat (BUILD.md §9 table, "no cameras"); if the camera end arrives contacts-away, add one half twist along run 2 (BUILD.md §3.2); TROUBLESHOOTING.md §2.1, §11.5.

#### FIT-06 Close the lid: screws, front wall, 4th corner ★
- **Purpose:** open issues 5 (three lid screws) and 6 (front wall bowing).
- **Steps:**
  1. Lower the lid on; check that the front wall's top edge sits in front of the rib under the lid top. Fasten 3 × M3 × 8 from underneath.
  2. With a feeler gauge, measure the gap between the front wall's top edge and the lid at the centre and at both ends.
  3. Shake the case gently next to your ear; press the floor's far back corner (the unscrewed one).
  4. Repeat after 24 h (PETG creep) and after Phase 6 (heat).
- **PASS:** front-wall gap ≤ 0.5 mm along the whole edge, no outward bow visible; no rattle; the free corner moves ≤ 0.5 mm under finger pressure.
- **Record:** gaps (mm) at 3 points, at 0 h / 24 h / after Phase 6.
- **If it fails →** case README open issues 5–6 (foam pad, hot glue, lower `tol`); folded cable bunching up: TROUBLESHOOTING.md §11.6.

#### FIT-07 microSD reach through the floor slot ★
- **Purpose:** open issue 3. The socket position and card overhang are assumed; the Pi 5 socket is assumed **not** to be push-push.
- **Steps:** with the case closed, insert the card through the floor slot until it seats; boot (LED activity); shut down; remove it with a fingernail in the scoop. Repeat 5 times. Try once with a short fingernail (second person).
- **PASS:** 5/5 insertions seat and boot; 5/5 removals without tools (tweezers allowed as a documented fallback, but note it); card not damaged.
- **Record:** successes, whether tools were needed, whether the socket is push-push (record it: the docs assume not).
- **If it fails →** reduce `sd_gap` (min ~0.8) or deepen the scoop (case README open issue 3); TROUBLESHOOTING.md §8.1 (removing the card).

#### FIT-08 USB-C plug fit ★
- **Steps:** plug the 15 W PSU into the side-wall cutout with the case closed; wiggle gently; route the cable downward in a drip loop.
- **PASS:** plug seats fully (Pi boots, PSU not intermittent while wiggling); the back screw block doesn't stop the plug; no strain on the socket with the cable hanging.
- **Record:** fit (tight/ok/loose), any rubbing.
- **If it fails →** case README "USB-C cutout"; INC-03; TROUBLESHOOTING.md §11.7.

#### FIT-09 Power-button pin hole (mechanical)
- **Steps:** case closed, Pi off (no power). Insert a straightened paper clip through the Ø2.2 hole next to the microSD slot; feel for the plunger click.
- **PASS:** the clip reaches the plunger and gives a distinct click; it can't slip past the button onto other parts.
- **Record:** click yes/no, clip diameter used. Functional test: PWR-04.
- **If it fails →** `btn_cz`/`btn_protrude` (INC-05), `pwr_button = "flex"` (untested, open issue 7).

#### FIT-10 LED visibility
- **Steps:** case closed, powered. Look at the Ø2.5 LED hole from ~1 m in (a) room light, (b) under the grow lights, (c) with the case mounted as in Phase 7 (face down).
- **PASS:** red PWR and green activity flicker distinguishable in (a) and (b); in (c) visible to a standing person or with a phone camera.
- **Record:** visible yes/no per condition, viewing angle.
- **If it fails →** `led_window`; quick-start notes ("whether the green LED is visible through the case"); doc fix.

#### FIT-11 RTC battery placement
- **Steps:** BUILD.md §3.6: stick the cell inside the ring on the USB-C side wall, lead toward the bottom, plug into J5 "BAT". Close the lid.
- **PASS:** lead reaches J5 without tension (open issue 9); cell doesn't touch the camera or heatsink; adhesive pad holds after Phase 6.
- **Record:** lead slack (mm), whether the pad was included (order_list.csv: "adhesive pad inclusion unverified").
- **If it fails →** move the ring (`rtc_battery` in the .scad).

#### FIT-12 GoPro fingers on 2–3 real mounts ★
- **Purpose:** open issue 10 (GoPro fit varies by brand).
- **Steps:** for each mount: slide the fingers in, insert the M5 thumb screw, tighten by hand; then load the case sideways with a finger and watch for play. Leave each mount loaded (case hanging face down) for 1 h, then re-check.
- **PASS:** fingers enter without forcing or shaving plastic; no play after hand-tightening; no creep after 1 h; no cracking at the finger roots.
- **Record:** per mount: brand, fit (tight/ok/loose), play, the `prong_t`/`prong_gap` change needed if any.
- **If it fails →** `prong_t` 2.9, `prong_gap`; TROUBLESHOOTING.md §11.3.

#### FIT-13 Heatsink clearance
- **Steps:** stick the heatsink on the **SoC** (the large metal-lidded chip, not the RP1 or RAM). Close the case; look through the side vents.
- **PASS:** heatsink ≤ 10 mm tall; ≥ 1 mm clear of the camera connector and the ribbon loop.
- **Record:** heatsink height, clearance.
- **If it fails →** `hs_h`, `cool_clear`.

#### FIT-14 Wi-Fi antenna keep-out
- **Purpose:** the antenna zone is **assumed** from a board photo (case README "Wi-Fi").
- **Steps:** with the case open, compare the real board's copper-free antenna area with the assumed zone (bx 0–9, by 34–50). Check that no screw, insert or the M5 bolt sits within ~3 mm of it. The RF performance check is NET-06.
- **PASS:** real antenna area inside the assumed zone; no added metal within 3 mm.
- **Record:** photo with the zone marked.
- **If it fails →** `ant_b` in the .scad.

#### FIT-15 Fold200 cable: ribbon width vs the cage (`fpc_w`) ★
- **Purpose:** case README open issue 12. The cage fences and wedge lips are placed for a 16 mm ribbon (`fpc_w = 16`); they only hold a ribbon ≥ ~14 mm wide.
- **Steps:** with calipers, measure the 200 mm cable's width along its long middle section (at 3 points), at the 15-pin end and at the 22-pin end, and its thickness with the shield. Lay the cable in the printed body's cage between the side fences, without folding, and check that both edges sit under the lips.
- **PASS:** middle-section width ≥ 14 mm and within ± 0.5 mm of `fpc_w` (16); the ribbon slides between the fences without binding; the lips overlap both edges.
- **Record:** widths (3 points + both ends), thickness, fit in the cage.
- **If it fails →** re-export with `-D fpc_w=<measured>` (case README *Parameters*, open issue 12); TROUBLESHOOTING.md §11.6.

#### FIT-16 Fold200 cable: contact side and detection before and after folding ★
- **Purpose:** case README open issue 1 and *Contacts and cable orientation*. Replaces FIT-05 for the fold200 build. The official Standard–Mini cable is assumed same-side; the folds are all in one plane, so no twist should be needed.
- **Steps:** follow `hardware/case/README.md`, fold variant, *Assembly* steps 2–8:
  1. Lay the cable flat: both ends' gold contacts face the same way (INC-04)?
  2. Pi end: contacts **away from the flap** (toward the Ethernet jack). Camera end: contacts **toward the camera PCB**.
  3. Before folding: `$ rpicam-hello --list-cameras` (BRG-04).
  4. Form the Z over the ~6 mm former (runs 3, 2, 1), close the lid slowly, and repeat BRG-04 + `rpicam-still -o test.jpg` with the lid resting on; then again with the 3 × M3 fastened.
- **PASS:** `imx708_wide` detected before folding, after closing and after screwing; no half-twist needed (or, if one was needed, it is spread along run 2 and recorded); the lid closes without force; no crease.
- **Record:** contact face at each end; same-side or opposite-side; twist yes/no; number of re-dresses needed; photos of the folds before closing.
- **If it fails →** TROUBLESHOOTING.md §11.6, §2.1; re-seat checks in case README step 9.

#### FIT-17 Fold200 cable: torch check through the floor vents
- **Purpose:** the bottom fold must stay round and clear of the heatsink after closing (case README open issue 12, "Thickness and spring-back").
- **Steps:** case closed and screwed. Shine a torch up through the floor vents under the cable pack. Repeat after 24 h, after THM-05 and at the end of Phase 8.
- **PASS:** bottom fold visible, round (not flattened or creased) and not touching the heatsink at every check; camera still detected (Status → Camera "Camera Module").
- **Record:** photo through the vents at each check; any movement of the pack.
- **If it fails →** re-dress the folds, a drop of tape on the middle run (TROUBLESHOOTING.md §11.6).

#### FIT-18 Bio labels: QR scan from the printed strip and hang tag ★
- **Purpose:** the strip's QR uses 0.45 mm modules and was only verified in software (`hardware/label/README.md`, *QR check on the strip*; `tests/test_labels.py`). Check the real print.
- **Pre:** `python make_labels.py my_cams.csv -o labels_out --layout bio` printed at **100 %** on the lab printer (check the 100 mm ruler); strip stuck on the lid top in front of the USB-A opening; hang tag on the mount arm.
- **Steps:**
  1. Phone joined to the camera's hotspot (NET-01). Scan the strip's QR with the iPhone camera app and the Android camera/Lens, from ~15–30 cm, in room light and under the grow lights, with the case hanging lens-down.
  2. Same for the hang tag's QR.
  3. Read both labels: camera ID, Wi-Fi name, "Password: see lab password store", `10.42.0.1/setup` hint on the tag.
- **PASS:** both QRs open `http://10.42.0.1/` on both phones within 3 s of aiming; the strip fits the flat lid-top area without overhanging the USB-A opening; **no Wi-Fi password and no BLE PIN** printed anywhere; text readable at arm's length.
- **Record:** printer + dpi, scan success per phone/label/light, distance, photo of both labels on the case.
- **If it fails →** `--strip-size`, `--layout bio-strip-back,hang-tag` (label README); TROUBLESHOOTING.md §11.10.

#### MNT-01 Hang test, 5× weight (M1)
- **Purpose:** the strengthened back GoPro mount (case README *GoPro mount*; FEA in `hardware/case/fea/RECOMMENDATIONS.md`) holds 5× its weight for a day without creep or cracking.
- **Pre:** case assembled (or the lid alone with a dummy load); the real clamp/arm. Mark the joint with a pen line across both parts.
- **Steps:** hang the case lens-down from the arm by the GoPro joint. Tighten the thumb screw finger-tight + ¼ turn (main case; HQ: firmly). Add a bag of sand or water so the total is 5× the case mass (Wide fold: ~0.75 kg; HQ: ~1.8 kg, from the FEA HQ mass of 333 g × 1.10). Hold 24 h at room temperature, ideally in the grow room.
- **PASS:** no cracking or whitening at the finger roots or pad edges; no visible bending; the pen line on the joint has not moved; lid screws unchanged.
- **Record:** case variant, total hanging mass, duration, room temperature, photos of the roots before and after.
- **If it fails →** TROUBLESHOOTING.md §11.3; `mount_pos="quarter20"`; PRINTING.md §2.5 (mount region settings).

#### MNT-02 Twist / knock test (M2)
- **Purpose:** side knocks and twisting don't crack the finger roots (FEA load cases LC3/LC4).
- **Pre:** case on the arm at normal weight; a luggage or kitchen scale.
- **Steps:** push the lens end sideways (across the finger plane) with the scale to 20 N (2 kg) and release, 10× each side. Then push along the other horizontal axis to 20 N, 10×.
- **PASS:** no crack or whitening at the roots; the case returns to plumb with no permanent set. Slipping in the hinge direction is fine and intended.
- **Record:** case variant, force reached, any slip, photos of the roots.
- **If it fails →** TROUBLESHOOTING.md §11.3; HQ: `mount_pos="quarter20"`.

#### MNT-03 Clamp-crack check (M3)
- **Purpose:** tightening the thumb screw on a thin mating mount doesn't bend our fingers or whiten their roots (FEA load cases LC5/LC6).
- **Pre:** every GoPro clamp/arm you intend to use; calipers; bright light or magnifier.
- **Steps:** measure the mating middle finger thickness and the outer gap. Tighten finger-tight + ¼ turn and look at our two fingers from the end: they must not visibly bow toward each other. Then tighten ½ turn more than that, once, and inspect the roots for whitening.
- **PASS:** no whitening at finger-tight + ¼ turn; fingers don't bow visibly.
- **Record:** per mount: brand, mating finger thickness, outer gap, result. A mating finger < 2.9 mm = shim it with a 0.2 mm washer, or don't use that clamp.
- **If it fails →** shim or change the mount; TROUBLESHOOTING.md §11.3.

#### MNT-04 Monthly in-service inspection (M4)
- **Purpose:** catch creep, loosening or cracking during long runs.
- **Steps:** monthly in service, inspect the finger roots and pad edges in good light from both sides; check that the case still hangs plumb and that the thumb screw hasn't backed off.
- **PASS:** no whitening or cracks; hangs plumb; screw still tight.
- **Record:** date, findings, photos if anything changed.
- **If it fails →** reprint the part (don't glue it); USER_MANUAL.md §13.1.

### Phase 2: Bring-up

#### BRG-01 Flash Raspberry Pi OS Bookworm Lite (64-bit)
- **Steps:** BUILD.md §4 steps 1–7 exactly (Imager: Device Raspberry Pi 5; OS *Raspberry Pi OS (other) → Raspberry Pi OS Lite (64-bit)*, **Bookworm**; hostname `trellis-01`; user; lab Wi-Fi + country; **time zone**; SSH on). Boot, SSH in, `sudo apt update && sudo apt full-upgrade -y`, reboot.
- **PASS:** first boot ≤ 5 min to SSH; upgrade without errors.
- **Record:** Imager version, image name/date, whether Bookworm was the default or under "Legacy" (BUILD.md marks newer releases as unverified). Fill section 1.2.
- **If it fails →** TROUBLESHOOTING.md §0.2, §1.

#### BRG-02 Record the software configuration
- **Steps:** run every command in section 1.2; save the output: `$ { uname -a; cat /etc/os-release; dpkg -l | grep -E 'libcamera|picamera2|rpicam'; vcgencmd version; free -m; } > ~/config_P1-a.txt`.
- **PASS:** file saved and attached to the results.
- **Record:** the file.

#### BRG-03 Power at boot with the 15 W PSU
- **Purpose:** the Pi 5 expects a 5 A supply. With a 3 A supply it limits USB current; the case has no USB loads, but under-voltage must not occur.
- **Steps:** `$ vcgencmd get_throttled; vcgencmd pmic_read_adc EXT5V_V; vcgencmd get_config usb_max_current_enable; dmesg | grep -iE 'voltage|power supply|usb_max'`
- **PASS:** `throttled=0x0`; EXT5V ≥ 4.9 V at idle. (Load behaviour: PWR-07.)
- **Record:** all four outputs.
- **If it fails →** TROUBLESHOOTING.md §1.1.

#### BRG-04 Camera detected (`imx708_wide`) ★
- **Pre:** case open first time (FIT-16), then closed. Service not installed yet, or stopped.
- **Steps:** `$ rpicam-hello --list-cameras`
- **PASS:** lists `imx708_wide` with a 4608x2592 mode (also 2304x1296 and 1536x864 modes expected); no errors in `dmesg | grep -iE 'imx708|csi|rp1-cfe'`.
- **Record:** full output; which connector (`/base/axi/pcie@.../rp1/...`).
- **If it fails →** FIT-16; BUILD.md §9; TROUBLESHOOTING.md §2.1, §11.6.

#### BRG-05 `rpicam-still` test photo
- **Steps:** `$ rpicam-hello -t 5000` (no errors), then `$ rpicam-still -o test.jpg` and `$ rpicam-still --rotation 180 -o test_rot.jpg`. `PS> scp USER@<pi>:test*.jpg .`
- **PASS:** both files open; `test.jpg` is upside down in the case, `test_rot.jpg` the right way up; sharp centre; normal colours.
- **Record:** file sizes, observations.
- **If it fails →** TROUBLESHOOTING.md §2.

#### BRG-06 Run `install.sh`
- **Steps:** copy the repo (BUILD.md §5.1 option A or B). `$ cd ~/trellis-plant-cam/device && sudo bash install.sh --rtc` (leave out `--rtc` without the battery). Note the BLE PIN it prints. Reboot if `--rtc` was used. Then `$ systemctl status trellis-cam`.
- **PASS:** script ends without error; `active (running)`; `/opt/trellis-cam/` contains `trellis_cam/`, `hotspot.sh`, `diagnose.sh`; `~/trellis/config.yaml` created with `camera_id = trellis-01`; `/usr/local/sbin/trellis-set-clock` and `/etc/sudoers.d/trellis-cam` exist; `trellis-ble` active; re-running the script is harmless (idempotent).
- **Record:** script output (save it), install duration.
- **If it fails →** TROUBLESHOOTING.md §0.4, §5.1.

#### BRG-07 `diagnose.sh` on a fresh install ★
- **Steps:** `$ sudo bash /opt/trellis-cam/diagnose.sh`. Run it again after NET-01 (hotspot on).
- **PASS:** exit code 0; no FAIL lines; every WARN explained (e.g. "Clock plausibility" before NTP, "Gaps today" before the first full day). Expected PASS lines include **Power/throttling, Active, Enabled on boot, Camera owner, Web API, captures.csv, Port 80, Wi-Fi country, Adapter, Application, Packages, Unit file, Clock helper**, and after NET-01 also **Hotspot, Hotspot address, Captive-portal DNS**. The support bundle `trellis-diag-<hostname>-<UTC>.tar.gz` is written and contains no secrets (open it and grep for the hotspot password and the BLE PIN).
- **Record:** summary output; WARN list with explanations; bundle file name.
- **If it fails →** USER_MANUAL.md §10.5; TROUBLESHOOTING.md §0.1.

#### BRG-08 Service runs the real camera
- **Steps:** open `http://<pi>/` (on the lab Wi-Fi, before the hotspot). **Status** tab. Then `$ journalctl -u trellis-cam -b | grep -E 'camera configured|live view started|encoder'`
- **PASS:** **Status → Camera** = "Camera Module" (not "mock"); journal shows `camera configured: main=(4608, 2592) lores=(1280, 720) ... buffers=2` (record if it fell back to `buffers=1`) and, when live view is opened, `live view started (jpeg encoder on lores ...)` (on the Pi 5 the code uses the software `JpegEncoder`, never `MJPEGEncoder`). No `camera configuration (...) failed` warnings.
- **Record:** the journal lines.
- **If it fails →** TROUBLESHOOTING.md §2.1–2.2 (CMA: `grep -i cma /proc/meminfo`).

#### BRG-09 Newer OS release (optional)
- **Purpose:** BUILD.md §4 says it's unverified whether releases newer than Bookworm work.
- **Steps:** only if Imager's default Lite image is newer than Bookworm: flash it to a spare card and repeat BRG-04, BRG-06, BRG-07, CAM-02, NET-01.
- **PASS:** same results as on Bookworm; otherwise document "Bookworm only".
- **Record:** release name, differences. Result `N/A` if Bookworm is still the default.

### Phase 3: Camera & image pipeline

**Setup for this phase:** camera on a stand ~40 cm above a table with the ColorChecker, a grey card, the scale bar and a few plants; steady light. Copy photos to the laptop with `PS> scp USER@<pi>:trellis-data/<YYYY-MM-DD>/<name>.* .` Analysis scripts are in Appendix A.

#### CAM-01 Picamera2 / libcamera API surface
- **Purpose:** camera.py relies on assumptions about the installed Picamera2/libcamera: which AE control exists (`AeEnable` vs `ExposureTimeMode`, libcamera ≥ 0.5), `AnalogueGainMode`, `AfMode`, `PixelArraySize`, `queue=False` giving a fresh frame, `helpers.save_dng`, `MappedArray`.
- **Steps:**
  1. `$ sudo systemctl stop trellis-cam`, then run the snippet in Appendix A.1; `$ sudo systemctl start trellis-cam`.
  2. Fresh-frame check (`queue=False`): `$ t0=$(date +%s.%N); curl -s -X POST http://localhost/api/capture >/dev/null; echo $t0`, then read `metadata.FrameWallTime` in the newest sidecar (`$ ls -t ~/trellis-data/*/*.json | head -1 | xargs grep -o '"FrameWallTime": [0-9.]*'`).
- **PASS:** snippet runs; `Model` = `imx708_wide`; `PixelArraySize` = (4608, 2592); `AfMode` present; at least one of `AeEnable`/`ExposureTimeMode` present; `MappedArray` and `helpers.save_dng` importable. `FrameWallTime` present (USER_MANUAL maintainer note 11) and ≥ `t0`.
- **Record:** snippet output; `FrameWallTime − t0`.
- **If it fails →** file an S1/S2 issue with the versions from BRG-02.

#### CAM-02 Colour channel order (red/blue) ★
- **Purpose:** the main stream is `BGR888`, handed to Pillow as RGB, assuming Picamera2 stores it as `[R,G,B]` (camera.py, TROUBLESHOOTING.md §2.3). Wrong order swaps red and blue in every saved photo, thumbnail and snapshot, but not in live view.
- **Steps:**
  1. Put the ColorChecker (or a plain red and a plain blue object) in the centre, in white light.
  2. Compare: **Live** view, **Capture now** → the full-size JPEG in **Gallery**, its thumbnail, and the single-snapshot preview (`http://<pi>/api/preview.jpg`).
  3. On the laptop: `python patch.py <photo>.jpg x y w h` (Appendix A.2) on the red patch, then the blue patch.
- **PASS:** red patch R > B by ≥ 40 DN; blue patch B > R by ≥ 40 DN; live view, JPEG, thumbnail and preview show the same hues.
- **Record:** mean RGB of red, blue, green and the neutral 5 patch.
- **If it fails →** TROUBLESHOOTING.md §2.3 (report with `dpkg -l python3-picamera2` and a sample JPEG).

#### CAM-03 Orientation in the case ★
- **Steps:** case closed, defaults `hflip: true`, `vflip: true`. Put the scale bar (with handwritten text) in view, top of the sheet toward the top of the case (the USB/Ethernet end). Check live view, the JPEG and the thumbnail. Then untick **Flip horizontally** only and **Save settings**: the image must mirror. Restore.
- **PASS:** text readable (not mirrored), top of the scene at the top of the image, in all three views; toggling a flip changes the next photo; `events.csv` logs both changes.
- **Record:** observation; note what "top" means on the mounted case (for Phase 7 and the docs).
- **If it fails →** TROUBLESHOOTING.md §2.7.

#### CAM-04 Live view on the phone
- **Steps:**
  1. Phone on the hotspot (after NET-01) or the lab Wi-Fi. **Live** tab → **Start live view**. Then **Full screen**.
  2. Frame rate: on the Pi (adds a little load) `$ curl -s --max-time 10 http://localhost/live.mjpg | grep -a -c '^Content-Type: image/jpeg'` → divide by 10. Repeat with a phone watching at the same time.
  3. Latency: wave a hand, estimate the delay; or film the phone and the scene together.
  4. CPU: `$ top -b -n 1 | head -15` during streaming.
  5. Leave the stream open > 15 min: it must stop by itself (`LIVE_MAX_SECONDS` = 900 s).
  6. On iPhone, open the page **in the captive-portal sheet**: live view may fall back to refreshed snapshots (TROUBLESHOOTING.md §3.4). Note which.
  7. Switch the phone away and back: live view pauses and resumes.
- **PASS:** ≥ 5 fps at 1280×720 with one viewer (≥ 3 fps with two); latency ≤ 1 s; stream stops at ~15 min; CPU of the service ≤ 150 % (of 400 %).
- **Record:** fps (1 and 2 viewers), latency, CPU %, iOS sheet behaviour, SoC temperature after 10 min (also THM-02).
- **If it fails →** TROUBLESHOOTING.md §5.2, §3.7.

#### CAM-05 Exposure lock (manual) and return to auto ★
- **Steps:**
  1. **Settings → Exposure → Mode: manual**, **Exposure time (µs)** 20000, **Analogue gain** 1.0, **Save settings**. **Capture now**.
  2. Halve the light (switch off one lamp or cover half the light source). **Capture now**.
  3. **Mode: auto**, **Save settings**; **Capture now** in both light levels.
- **PASS:** sidecars of step 1–2: `metadata.ExposureTime` within ± 1 % of 20000 (whole line periods), `AnalogueGain` 1.0 ± 0.05, `DigitalGain` ≤ 1.05 (CALIBRATION.md §4.1 tip: unverified); image mean brightness drops by ≥ 30 % in step 2 (AE really off). In step 3 the exposure changes with the light and the brightness stays within ± 15 %.
- **Record:** ExposureTime, AnalogueGain, DigitalGain, mean brightness (Appendix A.2 on the whole frame) for the 4 photos; which control the code used (CAM-01).
- **If it fails →** camera.py `_controls_for` (`AeEnable` / `ExposureTimeMode`); TROUBLESHOOTING.md §2.5.

#### CAM-06 White balance lock
- **Steps:**
  1. **White balance → manual**, **Red gain** 2.0, **Blue gain** 1.6, **Save settings**, **Capture now**.
  2. Change the light colour (warm lamp vs grow light, or a coloured gel). **Capture now**.
  3. Back to **auto**: **Capture now** under both lights.
- **PASS:** steps 1–2 sidecar `ColourGains` = [2.0, 1.6] ± 0.01 and the grey patch's colour visibly shifts with the light (AWB really off); step 3 grey patch R/G and B/G within 0.9–1.1 under both lights.
- **Record:** ColourGains, ColourTemperature (CALIBRATION.md: may reflect the locked gains, unverified), grey-patch RGB.
- **If it fails →** CALIBRATION.md §4.

#### CAM-07 Calibrate & lock, "Lock only", settle time ★
- **Purpose:** `wait_settled` waits until AE/AWB stay within 2 % for 0.5 s (timeout 5 s); the real convergence time and whether live view stalls during calibration are unknown.
- **Steps:**
  1. Live view running on a phone. Press **Calibrate & lock**. Time it with the stopwatch; watch the live view.
  2. Read the notice; then **Settings**: exposure, WB and focus are now **manual** with the measured values. `$ tail -3 ~/trellis-data/events.csv`.
  3. Repeat with **Lock only: Exposure**, **White balance**, **Focus**: only that part changes.
  4. Repeat under flickering/dimming light (e.g. a PWM-dimmed LED at low level, or wave a hand over the lamp): expect the warning "Locked, but the camera was still adjusting after … s".
  5. Get the measured settle time: `$ curl -s -X POST -H 'Content-Type: application/json' -d '{}' http://localhost/api/calibrate | python3 -c "import json,sys; print(json.load(sys.stdin)['calibration'])"` (returns `settled`, `settle_s`).
- **PASS:** calibration finishes ≤ 8 s; `settled: true` in steady light; values copied into Settings; one event logged per calibration; live view freezes for no more than the calibration time and resumes by itself; each "Lock only" changes only its part.
- **Record:** wall time, `settle_s` (5 runs: min/median/max), live-view stall duration, flicker behaviour.
- **If it fails →** CALIBRATION.md §4.1, §11; TROUBLESHOOTING.md §5.6 (and §5.2 for a live-view stall).

#### CAM-08 Autofocus and lens position ★
- **Steps:**
  1. **Focus: auto** (focus before each shot). Put the target at 30, 40 and 100 cm from the lens (measure from the lens front). **Capture now** at each.
  2. **Focus: manual**, **Lens position** = 1/distance (3.3, 2.5, 1.0); **Capture now** at each distance. The hint should show "≈ 30 cm" etc.
  3. **continuous**: capture twice, look for hunting in live view.
- **PASS:** in auto, sidecar `AfCycleSuccess` true and `LensPosition` within ± 0.3 dioptre of 1/distance; manual photos as sharp as the auto ones (Focus check / zoom on the scale bar's 1 mm ticks); no hunting in continuous with a static scene.
- **Record:** LensPosition per distance (auto), sharpness verdict per pair, extra time of the AF cycle (CAM-11).
- **If it fails →** CALIBRATION.md §3.3–3.5 ("absolute accuracy of the dioptre scale: unverified"); TROUBLESHOOTING.md §2.4.

#### CAM-09 Focus check crop
- **Steps:** **Focus check** (Settings/Live tab). Compare with the same region in a full-size JPEG.
- **PASS:** shows a 640×360 **centre** crop at full resolution (1:1 pixels), the same orientation as the photos; returns in ≤ 3 s; doesn't stop live view for more than ~1 s.
- **Record:** response time; whether the crop matches the photo centre.
- **If it fails →** TROUBLESHOOTING.md §5.3.

#### CAM-10 Exposure check histogram vs real clipping
- **Steps:**
  1. Manual exposure; choose an exposure that clips a white card/lamp clearly (e.g. 4× the calibrated value). **Check exposure**: note the reported "clipped: X % highlights, Y % shadows".
  2. **Capture now** with the same settings. Run `python clip.py <photo>.jpg` (Appendix A.3).
  3. Repeat with a correct exposure and an underexposed one.
- **PASS:** UI/sidecar `ClippedHighPct` and `ClippedLowPct` within ± 1 percentage point of `clip.py` (the code works on a 320 px subsample); the warning "Highlights clipped … — lower exposure" appears when > 1 %; the histogram piles up at the right edge in the clipped case.
- **Record:** 3 × (UI %, sidecar %, clip.py %).
- **If it fails →** CALIBRATION.md §4.2.

#### CAM-11 Capture duration per photo
- **Steps:** on the Pi, 5 runs each: `$ curl -s -o /dev/null -w '%{time_total}\n' -X POST http://localhost/api/capture` for: (a) focus manual, N=1, live view off; (b) focus auto; (c) focus manual with live view streaming to a phone.
- **PASS:** (a) median ≤ 3 s; (b) ≤ (a) + 2 s; (c) ≤ (a) + 1 s; never longer than 50 % of the shortest planned interval (600 s → trivially true; matters for 10 s soak/power tests).
- **Record:** min/median/max for (a)–(c).
- **If it fails →** TROUBLESHOOTING.md §2.6.

#### CAM-12 Frame averaging N = 1 / 4 / 8 ★
- **Purpose:** check time, memory and the noise benefit (expected ~√N) on a 1 GB Pi 5. The code estimates the extra RAM at ~72 MB (N=1) and ~143 MB (N>1) for 12 MP.
- **Pre:** exposure, WB and focus locked (CAM-07); grey card filling ≥ 200×200 px in the centre; low light with gain 4–8 so noise is measurable (e.g. manual 20000 µs, gain 8).
- **Steps** for N = 1, 4, 8 (set **Noise reduction: average N frames**, or `{"camera":{"averaging":{"frames":N}}}` via `/api/config`):
  1. Peak RAM: in a second SSH session `$ pid=$(systemctl show -p MainPID --value trellis-cam); while sleep 0.2; do echo "$(grep VmHWM /proc/$pid/status) $(grep MemAvailable /proc/meminfo)"; done`.
  2. Take two captures 15 s apart with `curl -w '%{time_total}'` (as CAM-11).
  3. Laptop: `python noise.py A.jpg B.jpg x y w h` on the grey card (Appendix A.4).
  4. Check the sidecar: `AveragedFrames` = N, `AveragingSpanS`, `FrameWallTime` = middle of the burst; **Status → Noise reduction** "average N frames".
  5. Once with auto exposure and N=8: the sidecar should get `AveragingWithAutoExposure: true` and the UI a warning.
  6. Once at N=8 with live view streaming: watch for live-view stutter.
- **PASS:** capture time t(N) − t(1) ≤ (N − 1) × 0.1 s + 0.5 s; VmHWM rise ≤ 1.5 × the code estimate, `MemAvailable` never < 150 MB, no OOM (`journalctl -k | grep -i -E 'oom|killed process'`); noise ratio σ(1)/σ(N) ≥ 0.7 × √N (≥ 1.4 for N=4, ≥ 2.0 for N=8); metadata fields present and plausible; no ghosting of a still subject.
- **Record:** table N × (time, VmHWM, min MemAvailable, σ, ratio).
- **If it fails →** TROUBLESHOOTING.md §15.2–15.3; `device/config.example.yaml` comment on `averaging`; camera.py design notes; issue S2.

#### CAM-13 RAW (DNG) capture ★
- **Steps:**
  1. **Noise reduction & RAW → Save RAW (DNG) as well**, **Save a DNG on every Nth photo** = 1. **Save settings**. Check the journal: `camera configured ... raw=<format>` (not "RAW capture requested but no raw stream could be configured").
  2. **Capture now** × 3 with N=1, then × 3 with N=8, timing each (as CAM-11); log VmHWM (as CAM-12).
  3. Copy the `.dng` files; open them in **darktable** and **RawTherapee**.
  4. Set every_n = 3; take 6 photos: exactly 2 DNGs (1st and 4th).
  5. **Gallery → ZIP + RAW** (or `+RAW`): DNGs are included; plain **ZIP** excludes them.
- **PASS:** DNG 20–26 MB; opens in both programs with plausible colours after their default processing; resolution 4608×2592; sidecar `raw_file` = the DNG name and `RawSaved: true`; **Status → RAW (DNG)** counts up "saved since start"; capture time with RAW ≤ the time without + 2 s; peak RAM within the CAM-12 limit plus 30 MB; every_n pattern correct.
- **Record:** DNG size, time with/without RAW, VmHWM, orientation of the DNG (raw isn't flipped by the ISP: record whether the DNG is upside down and whether the orientation tag fixes it), colour verdict.
- **If it fails →** TROUBLESHOOTING.md §15.1; camera.py `_raw_candidates`, `_write_dng`; `docs/ideas/PI5_FEATURES.md` RAW notes.

#### CAM-14 Sidecar, captures.csv, thumbnails
- **Steps:** after the Phase 3 captures, inspect one sidecar and `captures.csv`.
- **PASS:** sidecar has `camera_id, file, trigger, timestamp_utc, timestamp_local, timestamp_unix, ntp_synced, software_version, resolution, settings, metadata` (with `ExposureTime, AnalogueGain, ColourGains, LensPosition, Lux, ColourTemperature, SensorTemperature, Histogram, ClippedHighPct, ClippedLowPct, FrameWallTime`), `raw_file`; `captures.csv` has one row per photo with the same values; thumbnails in `.thumbs/<date>/` 480 px wide; file name `trellis-01_YYYYMMDDTHHMMSSZ.jpg` matches `timestamp_utc`.
- **Record:** any missing/null field.
- **If it fails →** USER_MANUAL.md §9.3–9.4.

#### CAM-15 Sensor warm-up after power-on
- **Purpose:** CALIBRATION.md §2 step 5 recommends ≥ 30 min warm-up before calibrating ("unverified figure").
- **Steps:** cold start (Pi off ≥ 1 h); `{"schedule":{"interval_seconds":120}}` for 90 min; then restore. Plot `sensor_temperature` from `captures.csv` (or the dashboard **Sensor temperature** chart).
- **PASS:** temperature levels off (< 0.5 °C change per 10 min) within 60 min; record the actual time.
- **Record:** time to stable, start and final sensor temperature, ambient.
- **If it fails →** update CALIBRATION.md with the measured figure.

#### CAM-16 Sensor-resolution fallback (HQ Camera)
- **Purpose:** the code reads `PixelArraySize` and falls back to 4608×2592 if absent; config resolution larger than the sensor is clamped. Irrelevant for the CM3; matters for the HQ (4056×3040).
- **Result:** `N/A` for this prototype. Re-run in the HQ test plan: config `resolution` left at `[4608, 2592]` with an HQ → photos must come out 4056×3040 with a warning, not an error (TROUBLESHOOTING.md §2.2).

#### CAM-17 Auto-adjust: a setting change applies from the next photo (gain apply latency)
- **Purpose:** auto-adjust decides between captures and applies its patch through the normal config path; it "takes effect from the NEXT capture" (`device/trellis_cam/autoadjust.py`). On the real libcamera pipeline new `ColourGains` / `ExposureTime` / `AnalogueGain` take a few frames to reach the sensor and ISP. The unit tests use a fake camera, so this was never measured.
- **Pre:** exposure and WB locked (CAM-07 or setup wizard **Set colour & lock**); steady light; averaging N=4 (so a late change would show up inside a burst).
- **Steps:**
  1. Manual change: `curl -s -X POST -H 'Content-Type: application/json' -d '{"camera":{"white_balance":{"mode":"manual","colour_gains":[2.4,1.4]},"exposure":{"mode":"manual","exposure_time_us":15000,"analogue_gain":2.0}}}' http://localhost/api/config`, then **immediately** `curl -s -X POST http://localhost/api/capture`. Repeat 5 times with alternating values.
  2. Automatic change: **Settings → Automatic adjustment → Exposure: bounded**; halve the light; take captures at a 60 s interval until `events.csv` shows an `auto_adjust` row; look at the sidecar of the photo **after** it.
  3. Compare each sidecar's `metadata.ColourGains`, `ExposureTime`, `AnalogueGain` with the requested values; the photo's `auto_adjust.changes_after_this_frame` names the change that the next photo must show.
- **PASS:** the first photo after each change already carries the new values (ColourGains ± 0.01, ExposureTime ± 1 %, AnalogueGain ± 0.05); no photo shows a mix (brightness of the averaged JPEG consistent with the new values, no banding between burst frames); capture time not longer than CAM-11 + 1 s.
- **Record:** per change: requested vs sidecar values for the next 2 photos; how many frames the camera needed (if the code had to wait).
- **If it fails →** S2 issue against `camera.py` `_apply_controls` (wait for the controls to land before capturing); TROUBLESHOOTING.md §16.1.

#### CAM-18 DNG AsShotNeutral vs the sidecar ★
- **Purpose:** RAW is saved so white balance can be redone later; the desktop re-white-balance relies on the DNG's `AsShotNeutral` agreeing with the sidecar (`metadata.ColourGains`, and `auto_adjust.wb_lock.as_shot_neutral` / `auto_adjust.reference_patch.as_shot_neutral` = [1/R gain, 1, 1/B gain]).
- **Pre:** RAW on every photo (CAM-13); WB locked with a grey card via **Set colour & lock**; then one run with WB `reference` and a reference patch drawn.
- **Steps:**
  1. **Capture now** × 3 in each WB mode; copy the `.dng` + `.json` files.
  2. `PS> exiftool -AsShotNeutral -ColorMatrix1 -Orientation <file>.dng` (or `python -c "import rawpy; ..."`).
  3. Compute `[1/ColourGains[0], 1, 1/ColourGains[1]]` from the sidecar `metadata`, and read `auto_adjust.wb_lock.as_shot_neutral` and (reference mode) `auto_adjust.reference_patch.as_shot_neutral`; in `captures.csv` the columns `asshot_neutral_r` / `asshot_neutral_b`.
  4. Open the DNG in darktable/RawTherapee with "camera white balance": the grey card must look neutral.
- **PASS:** DNG `AsShotNeutral` equals 1/ColourGains from the same photo's sidecar within 1 %; in locked mode it equals `wb_lock.as_shot_neutral` within 1 %; in reference mode the sidecar's `reference_patch.as_shot_neutral` makes the card neutral (R/G and B/G 0.97–1.03) when applied in the raw editor; the grey card looks neutral with camera WB.
- **Record:** the three neutrals per photo; the card's R/G, B/G after raw processing.
- **If it fails →** S2 issue (Picamera2 `save_dng` writes a different neutral, or the sidecar records the wrong gains); TROUBLESHOOTING.md §15.1, §16.3; CALIBRATION.md (RAW re-white-balance).

### Phase 4: Networking & access

#### NET-01 Hotspot comes up and is visible ★
- **Steps:** `$ sudo /opt/trellis-cam/hotspot.sh up Trellis-trellis-01 <password>` (or `install.sh --hotspot --ssid … --password …`). SSH drops. On both phones: Wi-Fi list. `$ sudo /opt/trellis-cam/hotspot.sh status` (from a laptop on the hotspot: `ssh USER@10.42.0.1`).
- **PASS:** SSID visible on both phones within 60 s; 2.4 GHz, WPA2; Pi at 10.42.0.1; survives a reboot (hotspot back ≤ 90 s after power-on, BUILD.md "about 1 minute").
- **Record:** time from power-on to SSID visible; `status` output.
- **If it fails →** TROUBLESHOOTING.md §3.1 (Wi-Fi country).

#### NET-02 iPhone: captive popup and page ★
- **Steps:** forget the network first if previously joined. Join the hotspot; wait for the captive sheet. Use the UI in the sheet; try a **ZIP** download in the sheet. Then tap **Cancel** → choose "use without internet" if offered; open **Safari** → `http://10.42.0.1/`.
- **PASS:** the sheet opens the Trellis page within 10 s of joining; in Safari everything works (live view, settings save, ZIP and full-size downloads).
- **Record:** iOS version; popup yes/no; sheet limitations seen (live view as snapshots? downloads?); the exact wording iOS uses for "use without internet" (TROUBLESHOOTING.md §3.4 is unverified).
- **If it fails →** TROUBLESHOOTING.md §3.2, §3.4.

#### NET-03 Android: captive popup, "no internet", mobile data ★
- **Steps:** with mobile data **on**: join; tap the "Sign in to network" notification; then open Chrome → `http://10.42.0.1/`. Watch for "no internet" prompts and whether the phone switches back to mobile data. Repeat with mobile data **off**. Repeat with **Private DNS** set to a provider (expected to break the popup).
- **PASS:** page reachable at `http://10.42.0.1/` in all cases once "keep connection" is chosen or mobile data is off; the phone stays on the hotspot for ≥ 10 min of use.
- **Record:** Android version/vendor; popup yes/no; the exact prompt wording; behaviour with mobile data on.
- **If it fails →** TROUBLESHOOTING.md §3.3, §3.5.

#### NET-04 Phone clock sync without NTP ★
- **Steps:**
  1. Pi in hotspot mode (no internet). Make the clock wrong: `$ sudo timedatectl set-ntp false; sudo date -s "@$(( $(date +%s) - 600 ))"` (10 min slow).
  2. Open the web UI on a phone with a correct clock.
  3. `$ tail -2 ~/trellis-data/events.csv`; `$ date`.
  4. Then on the lab Wi-Fi with NTP synced: the UI must **not** change the clock; `$ sudo /usr/local/sbin/trellis-set-clock $(date +%s)` must refuse ("clock is NTP-synchronised").
  5. Restore: `$ sudo timedatectl set-ntp true`.
- **PASS:** notice "The Pi clock was off by … s and has been set from this phone's clock"; **Status → Pi clock** within 2 s of the phone; `events.csv` has `clock_set` with `drift_seconds` ≈ −600; with drift ≤ 5 s nothing is changed; NTP case refused. With the RTC fitted, `sudo hwclock -r` afterwards matches (the helper writes it).
- **Record:** drift reported, residual difference, events row.
- **If it fails →** TROUBLESHOOTING.md §7.2; CALIBRATION.md §8.

#### NET-05 Several clients at once
- **Steps:** both phones + laptop on the hotspot; live view on both phones; laptop downloads a day ZIP; a scheduled capture happens meanwhile (interval 60 s).
- **PASS:** no client is dropped; the scheduled capture is on time (± 5 s, `captures.csv`); live view continues on both phones (slower is OK).
- **Record:** fps per phone during the download; ZIP throughput (MB/s).
- **If it fails →** TROUBLESHOOTING.md §3.7.

#### NET-06 Wi-Fi range with the case closed (antenna zone)
- **Steps:** Android with a Wi-Fi analyser app (or iPhone with the Airport Utility Wi-Fi scanner). Measure RSSI at 1, 3, 5 and 10 m line of sight, with the case (a) open and (b) closed and mounted face down as in Phase 7. At each distance, start live view.
- **PASS:** closed case ≤ 6 dB worse than open at each distance; live view usable (≥ 3 fps) at 5 m.
- **Record:** RSSI table, fps at 5 m and 10 m.
- **If it fails →** FIT-14; case README "Wi-Fi" (no metal bracket near the GPIO-side bottom corner).

#### NET-07 BLE toggle with nRF Connect (iOS) ★
- **Pre:** hotspot set up (NET-01); PIN from `$ sudo grep '^pin' /etc/trellis/ble.conf`.
- **Steps:** nRF Connect → **Scanner** → find `Trellis-…` → **Connect**. In the service `a5520001-…`, write UTF-8 text to **Hotspot** (`a5520002-…`): `<PIN>:off`, read **Result** (`a5520004-…`); check the SSID disappears. Then `<PIN>:on`; then `<PIN>:toggle`. Enable notifications.
- **PASS:** `ok:off` / `ok:on` results; the hotspot follows within 15 s each time; Hotspot value reads `on`/`off` correctly; characteristic names shown (User Description descriptors).
- **Record:** iOS + nRF Connect version; time per switch; any pairing prompt.
- **If it fails →** TROUBLESHOOTING.md §4.1, §4.5; `device/ble/README.md`.

#### NET-08 BLE toggle with `toggle.html` (Android Chrome)
- **Pre:** `device/ble/toggle.html` hosted on an HTTPS static host (GitHub Pages, Netlify Drop, …), opened in Chrome on Android. Chrome has the "Nearby devices" permission.
- **Steps:** **Connect to camera** → pick `Trellis-…` → enter the PIN → switch off/on. Also try iPhone with the **Bluefy** browser (optional).
- **PASS:** both switches work; status shown matches reality; "Remember" keeps the PIN after reload.
- **Record:** Android/Chrome version, hosting URL used, problems.
- **If it fails →** TROUBLESHOOTING.md §4.4.

#### NET-09 Wrong PIN and lockout
- **Steps:** write `0000:on` (wrong) five times; read Result after each; then the correct PIN; wait 60 s; correct PIN again. Then 5 more wrong PINs: lockout should be 120 s. Clear by `$ sudo systemctl restart trellis-ble`.
- **PASS:** `err:pin (4 left)` … countdown; 6th write → `err:locked <n>s` even with the correct PIN; works again after 60 s; second lockout ≈ 120 s; restart clears it.
- **Record:** Result strings, lockout durations.
- **If it fails →** TROUBLESHOOTING.md §4.2.

#### NET-10 Auto-off only for BLE-started sessions
- **Steps:**
  1. Set `auto_off_minutes = 2` in `/etc/trellis/ble.conf`; `$ sudo systemctl restart trellis-ble`.
  2. (a) Hotspot on **at boot**, no phone connected: wait 5 min → must stay on.
  3. (b) `<PIN>:off`, then `<PIN>:on` over BLE, no Wi-Fi client: after ~2 min → off; Result `auto-ok:off`.
  4. (c) BLE `on`, a phone joins within 1 min and stays 5 min → stays on; phone leaves → off ~2 min later.
  5. Restore `auto_off_minutes = 30`, restart the service.
- **PASS:** (a) stays on, (b) off at 2 min ± 30 s, (c) as described.
- **Record:** times.
- **If it fails →** TROUBLESHOOTING.md §4.3.

#### NET-11 Power cycle restores the hotspot ★
- **Steps:** BLE `off`; then pull and reconnect power (or press the power button twice: PWR-04).
- **PASS:** hotspot visible again ≤ 90 s after power-on; web UI reachable; schedule continues.
- **Record:** time to SSID.
- **If it fails →** TROUBLESHOOTING.md §3.1, §4.3; `device/ble/README.md` (autoconnect must never be disabled).

#### NET-12 Bluetooth and Wi-Fi coexistence
- **Steps:** phone A streams live view over the hotspot; phone B connects over BLE (nRF Connect), enables notifications on **Status** (`a5520003-…`) and reads it every few seconds for 5 min, without switching the hotspot. Compare live-view fps (CAM-04 method) with and without the BLE connection.
- **PASS:** fps drop ≤ 30 %; no Wi-Fi disconnects (`$ journalctl -b | grep -iE 'wlan0|brcmf' | grep -iE 'disconnect|fail'` empty); BLE stays connected.
- **Record:** fps with/without BLE, errors.
- **If it fails →** TROUBLESHOOTING.md §4.6.

#### NET-13 SSH and scp over the hotspot
- **Steps:** laptop joins the hotspot; `PS> ssh USER@10.42.0.1`; `PS> scp -r USER@10.42.0.1:trellis-data/<YYYY-MM-DD> .` (≥ 100 photos).
- **PASS:** works; throughput ≥ 2 MB/s.
- **Record:** MB/s.
- **If it fails →** TROUBLESHOOTING.md §0.2 (SSH), §3.7 (slow downloads); USER_MANUAL.md §7.2.

#### NET-14 Setup wizard end-to-end on an iPhone ★
- **Purpose:** first-boot flow on a fresh install: join Wi-Fi → captive portal → the wizard at `/setup` → 10 steps → schedule started. `/` redirects to `/setup` while `setup_completed` is false and no photo exists yet (`setup_wizard.should_redirect`).
- **Pre:** fresh install (BRG-06 on a spare card, or `setup_completed: false` and an empty `trellis-data`); hotspot on; USB stick plugged in; tray, grey card and lights as in Phase 7; iPhone has never joined this SSID.
- **Steps:**
  1. Join `Trellis-<camera_id>`. Note whether the captive sheet opens and on which page it lands.
  2. Walk through all 10 steps in the sheet or in Safari (Welcome & clock, Experiment, Storage, Framing, Focus, Lights & dark-skip, Colour & exposure (**Set colour & lock**), Image quality, Schedule, Test & start), using the real tray.
  3. On the last step take the test photo and start the schedule. Then open `http://10.42.0.1/` again: no redirect; **Status** shows the schedule running.
  4. Check `setup_report.json` and the `setup` row in `events.csv`; **Re-run setup** later shows the earlier setup time (not empty brackets).
- **PASS:** captive sheet (or the first page in Safari) lands on `/setup`; all 10 steps complete without help or errors; clock set from the phone; the schedule runs afterwards (next slot on time); the storage step shows the USB stick and a plausible "fits" estimate; nothing in the flow asks for or displays the hotspot password.
- **Record:** iOS version; captive-sheet behaviour (which page, whether the sheet stayed usable for all steps); time for the whole wizard; any step that confused the user.
- **If it fails →** TROUBLESHOOTING.md §17.1, §3.2, §3.4.

#### NET-15 Setup wizard end-to-end on an Android phone ★
- **Steps:** as NET-14 on Android (mobile data on, then repeated with it off): tap the "Sign in to network" notification; complete the 10 steps in the captive browser or in Chrome at `http://10.42.0.1/` (it must redirect to `/setup`).
- **PASS:** as NET-14; the phone stays on the hotspot for the whole wizard (no switch to mobile data mid-way).
- **Record:** Android version/vendor; captive behaviour; total time; stuck points.
- **If it fails →** TROUBLESHOOTING.md §17.1, §3.2, §3.3.

### Phase 5: Time & power

#### PWR-01 RTC battery charging configuration ★
- **Pre:** battery fitted (FIT-11), `install.sh --rtc`, rebooted. Result `N/A` without a battery.
- **Steps:** `$ grep rtc_bbat_vchg /boot/firmware/config.txt; cat /sys/class/rtc/rtc0/charging_voltage; sudo hwclock -r; date`
- **PASS:** line present; `charging_voltage` = 3000000; `hwclock -r` within 1 s of `date`; diagnose.sh "RTC" PASS; **Status → Real-time clock** "present (/dev/rtc0)".
- **Record:** outputs.
- **If it fails →** BUILD.md §3.6.

#### PWR-02 Time survives a power cut (with battery) ★
- **Steps:**
  1. NTP-synced time; `$ sudo hwclock -w`. Enable the hotspot (no internet).
  2. Pull power for 30 min; restore; **do not** open the web UI. SSH in from the laptop on the hotspot: `$ date -u +%s` vs the laptop/phone time.
  3. Repeat with an overnight cut (≥ 8 h).
  4. Check the first captures after boot: their timestamps vs the reference.
- **PASS:** offset ≤ 2 s after 30 min and after the overnight cut; first scheduled capture lands on the correct slot.
- **Record:** offsets, cut durations.
- **If it fails →** TROUBLESHOOTING.md §7.1, §7.3.

#### PWR-03 Time after a power cut without battery
- **Steps:** unplug the RTC battery (power off first). Repeat PWR-02 step 2 (30 min). Note the boot time; take a scheduled capture before opening the UI; then open the UI on a phone.
- **PASS (behaviour as documented):** the clock is wrong before the phone visit (record by how much and where it came from); those sidecars have `ntp_synced: false`; the phone visit corrects it and logs `clock_set`; later photos are correct; no crash or duplicate-file errors.
- **Record:** clock offset at boot, number of affected frames, `events.csv` rows.
- **If it fails →** TROUBLESHOOTING.md §7.1. Feeds the decision "RTC battery mandatory?".

#### PWR-04 Power button: one press = clean shutdown ★
- **Purpose:** never checked on this exact image (BUILD.md §3.7, quick-start notes, PI5_FEATURES §4).
- **Steps:**
  1. Service running; note the time. One short press with the paper clip (FIT-09).
  2. Time until the status LED turns **red** (halted; TROUBLESHOOTING.md §1.3.1); measure power draw with the USB meter (should drop to the halt level).
  3. Re-apply nothing; press once more → it must boot.
  4. Check: `$ journalctl -b -1 | tail -20` (orderly shutdown), `$ grep -E 'service_stop|service_start' ~/trellis-data/events.csv | tail -2`.
  5. Accidental double press: press twice within 1 s while running, note behaviour.
- **PASS:** one press → halt within 30 s; previous boot's journal ends with a normal shutdown; `service_stop` logged before the next `service_start`; second press boots; no fsck repairs at next boot (`$ journalctl -b | grep -i fsck`).
- **Record:** time to halt, halted power (W), LED behaviour (for the docs and FIT-10).
- **If it fails →** TROUBLESHOOTING.md §1.3.2; PI5_FEATURES §4; docs.

#### PWR-05 Power cut during capture: no corrupt JPEG/JSON (≥ 10 pulls) ★
- **Purpose:** the service writes to temp files, fsyncs, then renames (capture.py). This must hold on the real SD card.
- **Pre:** interval 10 s (`{"schedule":{"interval_seconds":10}}`), averaging N=8 and RAW on (longest write window), live view on a phone (extra load). Note the photo count.
- **Steps:**
  1. Pull the USB-C plug at a random moment (use a random number 0–9 s after a capture starts, from the stopwatch). Wait 10 s; reconnect; wait for the hotspot.
  2. Repeat ≥ 10 times (aim for 3+ pulls during the JPEG/DNG write: when the green LED is busy).
  3. Copy the whole `trellis-data` folder and run `python check_data.py <folder>` (Appendix A.5). Run `diagnose.sh`. `$ journalctl -k -b | grep -iE 'mmc|ext4|fsck|error'`.
- **PASS:** 0 truncated/undecodable final JPEGs; every JPEG has a valid sidecar and vice versa; `captures.csv`/`events.csv` parse (a missing last row is acceptable, a garbled row is not); no DNG < 20 MB; leftover `.capture-tmp.*` allowed (harmless); filesystem mounts clean every time; service resumes after each boot.
- **Record:** pulls, check_data output, any `_2` files, kernel errors.
- **If it fails →** TROUBLESHOOTING.md §1.2; issue S1.

#### PWR-06 Scheduler after a backward/forward clock step ★
- **Steps:** interval 60 s; NTP off (`$ sudo timedatectl set-ntp false`).
  1. Backward: `$ sudo date -s "@$(( $(date +%s) - 300 ))"` (5 min back). Watch `$ journalctl -u trellis-cam -f`.
  2. Forward: `$ sudo date -s "@$(( $(date +%s) + 600 ))"` (10 min ahead).
  3. Restore NTP / phone sync.
- **PASS:** (1) journal "clock moved backwards … rescheduling"; next capture on the next aligned minute of the new time; no crash; no overwritten files (`_2` suffix only if a name repeats). (2) "skipping slot … late (clock jump?)" and the schedule continues on the next slot.
- **Record:** journal lines, filenames around the step.
- **If it fails →** TROUBLESHOOTING.md §6.3, §6.5.

#### PWR-07 Under-voltage under load (15 W PSU) ★
- **Steps:** with live view on two phones + averaging N=8 every 10 s + BLE connected for 15 min: `$ watch -n 5 'vcgencmd get_throttled; vcgencmd pmic_read_adc EXT5V_V'`; read the USB power meter (peak W).
- **PASS:** `get_throttled` never shows bit 0 or 16 (under-voltage); EXT5V ≥ 4.8 V; peak power recorded.
- **Record:** min EXT5V, peak W, get_throttled values.
- **If it fails →** switch to the 27 W PSU; TROUBLESHOOTING.md §1.1; decision "PSU".

#### PWR-08 Service crash recovery
- **Steps:** `$ sudo systemctl kill -s KILL trellis-cam`; wait 15 s; `$ systemctl status trellis-cam`; `$ tail -2 ~/trellis-data/events.csv`.
- **PASS:** service back (`Restart=always`) ≤ 15 s; camera reopened (Status → Camera "Camera Module"); `service_start` logged; next scheduled capture on time.
- **Record:** restart time.
- **If it fails →** TROUBLESHOOTING.md §2.1, §5.1.

### Phase 6: Thermal

**Logger (all tests):** in a second SSH session:

```bash
f=~/thermal_$(date +%Y%m%d_%H%M).csv; echo "time,temp,throttled,arm_hz" > $f
while sleep 10; do echo "$(date +%T),$(vcgencmd measure_temp | tr -dc '0-9.'),$(vcgencmd get_throttled | cut -d= -f2),$(vcgencmd measure_clock arm | cut -d= -f2)" >> $f; done
```

Case **closed**, mounted as in use (face down), out of direct sun unless that is the test. Record the ambient temperature at the start and end of each test. Pass for every test: **max SoC temperature < 80 °C** and `get_throttled` = `0x0` (no bits 1–3 or 17–19 set).

#### THM-01 Idle, closed case
- **Steps:** service running, schedule on (10 min), no live view; log 30 min.
- **PASS:** as above; also record the steady-state value.
- **Record:** ambient, steady SoC °C, max °C, throttled.

#### THM-02 Live view 10 min (and to the 15 min cap)
- **Steps:** start live view on one phone; log 15 min (until the stream stops itself).
- **PASS:** as above.
- **Record:** temperature at 0/5/10/15 min, rise over idle.

#### THM-03 Averaging N=8 every minute for 1 h ★
- **Steps:** `{"camera":{"averaging":{"frames":8}},"schedule":{"interval_seconds":60}}`; log 60 min; add 5 min of live view at the end.
- **PASS:** as above; no missed slots (`captures.csv` 60 ± 1 rows).
- **Record:** max °C, ambient, missed slots.
- **If it fails →** TROUBLESHOOTING.md §11.1; case README open issue 4; decision "Active Cooler".

#### THM-04 Worst case at the warmest expected ambient (optional, recommended)
- **Steps:** THM-03 + continuous live view, at the warmest ambient you expect (greenhouse summer: ~30–35 °C; use a heated room or a box). Extrapolate: SoC °C + (35 − ambient).
- **PASS:** measured or extrapolated max < 80 °C, no throttling.
- **Record:** ambient, max °C, extrapolation. Decision input for passive vs active cooling.

#### THM-05 Thermal re-run with the folded cable in the bio case ★
- **Purpose:** the fold200 cable pack sits along the USB-C side next to the heatsink, and the bio case and the USB stick change the airflow. THM-01–03 must be repeated on the final build (case README open issues 4 and 12).
- **Pre:** final build: bio case, folded 200 mm cable, USB stick in the outer USB 3.0 port, closed and hanging lens-down.
- **Steps:** repeat THM-01 (30 min idle) and THM-03 (averaging N=8 every minute for 1 h, RAW on every photo to the stick, 5 min live view at the end). Afterwards FIT-17 (torch check).
- **PASS:** as the phase rule (< 80 °C, `get_throttled` = `0x0`); max SoC temperature within + 3 °C of the earlier THM-03 (if that was run on another case/cable); no missed slots; the cable pack still clear of the heatsink.
- **Record:** ambient, max °C, steady idle °C, stick temperature by touch (warm/hot), missed slots.
- **If it fails →** TROUBLESHOOTING.md §11.1; decision "Cooling".

### Phase 7: Imaging the seedling tray

**Setup:** tray of ~20 seedlings on a marked position; scale bar flat on the tray **at plant height**; ColorChecker at the tray edge; grow lights on their timer. Measure the height from the lens front to the soil.

#### IMG-01 / IMG-02 / IMG-03 Mount at 30 cm, 40 cm and 1 m; measure px/mm
- **Steps** (each height):
  1. Mount with a rigid GoPro clamp/arm; level the tray and the lens face with a phone spirit level (BUILD.md §11).
  2. **Calibrate & lock** (or **Lock only: Focus** + manual exposure); **Focus check**.
  3. **Capture now**; copy the JPEG; measure the scale bar's 120 mm in pixels (dashboard **Measure scale**, or any image viewer) → px/mm. Measure at the centre and with a second bar at a tray corner.
  4. Note the tray coverage (what fraction of the frame the tray fills).
- **PASS:** px/mm at the centre within ± 15 % of BUILD.md §11: **~6.2 (30 cm), ~4.7 (40 cm), ~1.9 (1 m)**; whole tray in frame at 30 and 40 cm; all seedlings sharp at the chosen focus.
- **Record:** height, px/mm centre and corner, coverage, LensPosition, sharpness in the corners.
- **If it fails →** CALIBRATION.md §3, §6.1.

#### IMG-04 Edge distortion (checkerboard)
- **Steps:** at 30 and 40 cm, photograph the checkerboard (measured square size) at the centre and at a corner of the frame. Run `python checker.py <photo>.jpg <square_mm>` (Appendix A.6).
- **PASS:** information for the decision (no hard limit): record the square size in px at centre vs corner, and the max line bow; corners found by OpenCV (9×6).
- **Record:** centre px/mm, corner px/mm, ratio (expect corner < centre with the Wide's barrel distortion), bow in px.
- **If it fails →** CALIBRATION.md §6.2.

#### IMG-05 Depth of field over the canopy
- **Steps:** at the chosen height, place an object 5 cm and 10 cm above the soil (simulating growth). Focus at soil + 2 cm. Capture.
- **PASS:** scale bar ticks resolvable (1 mm) at soil level and at +5 cm; note +10 cm.
- **Record:** sharp yes/no per level (CALIBRATION.md §3.4 DOF figures are theoretical).

#### IMG-06 Dark-skip thresholds with grow lights on/off ★
- **Steps:** CALIBRATION.md §7.2:
  1. Lights on → **Capture now** → **Status → Light (last frame)**: brightness *B_on*, *L_on* lux.
  2. Lights off (real night: indicator LEDs, corridor light) → **Capture now** → *B_off*, *L_off*.
  3. Dimmest wanted frame (light ramp/dawn), if any.
  4. Set **Min. brightness** and **Min. light (lux)** (≈ 3 × the off reading, ≤ ½ the dimmest wanted); **Save settings**.
  5. Run overnight with the planned interval.
- **PASS:** next morning: **Status → Skipped (dark)** count = number of slots in the lights-off period ± 1; `skipped.csv` rows all inside the lights-off period; **no** skipped slot while lights were on; no dark frame saved.
- **Record:** B_on, L_on, B_off, L_off, thresholds chosen, skips vs expected. Note whether the lux estimate behaves under horticultural LEDs (CALIBRATION.md: unverified).
- **If it fails →** TROUBLESHOOTING.md §6.2.

#### IMG-07 Glare: domes and wet soil
- **Steps:** captures with (a) dome on, (b) dome off, (c) right after watering, (d) 1 h after watering. **Check exposure** on each.
- **PASS:** information: record `ClippedHighPct` and the visible glare area; choose a mitigation (BUILD.md §11 step 7).
- **Record:** ClippedHighPct per case, photos.

#### IMG-08 Light flicker / banding under the grow lights
- **Steps:** manual exposure at 5000, 10000 and 20000 µs (50 Hz mains; use 8333-µs multiples at 60 Hz). For each: 10 × **Capture now** 5 s apart. Compute mean brightness per frame (Appendix A.2 on the whole frame).
- **PASS:** at the chosen exposure: frame-to-frame brightness std ≤ 1 % of the mean; no horizontal bands.
- **Record:** std % per exposure; banding yes/no (USER_MANUAL maintainer note 7, TROUBLESHOOTING.md §2.5: unverified advice).

#### IMG-09 Colour stability over a day (locked WB)
- **Steps:** with WB and exposure locked, the ColorChecker in frame, run one light period. Measure the neutral patch with `patch.py` on frames at start, middle and end.
- **PASS:** grey-patch mean drifts ≤ 3 % in each channel over the day (apart from real light changes).
- **Record:** RGB at three times; sensor temperature at those times.

#### IMG-10 24 h dry run with the chosen configuration
- **Steps:** chosen height, interval (10 or 15 min), thresholds, averaging N, RAW every_n, exposure locked. Run 24 h; then `check_data.py` and `diagnose.sh`.
- **PASS:** captures = expected (active slots − skipped); no errors; settings frozen for Phase 8.
- **Record:** config (export it: **Settings → Copy settings to another camera → Export settings**), counts.

### Phase 8: Soak test (7 days unattended)

**Pre:** IMG-10 passed. Configuration frozen and exported. Start: note the date/time, photo count, `df -h`, service RSS (`ps -o rss= -p $(systemctl show -p MainPID --value trellis-cam)`). Add a cron logger: `$ crontab -e` → `*/5 * * * * echo "$(date -Is),$(vcgencmd measure_temp),$(vcgencmd get_throttled)" >> /home/USER/soak_thermal.csv`. **Daily (≈ 20 min):** run `sudo bash /opt/trellis-cam/diagnose.sh --out ~/soak_diag`, write down the room temperature, glance at the live view and the last photo. Don't change settings; if you must, it shows up in `events.csv`.

#### SOAK-01 Capture count vs expected ★
- **Steps:** after 7 days: expected = number of slots in the active hours; actual = rows in `captures.csv` with `trigger = schedule`; skipped = rows in `skipped.csv`.
- **PASS:** actual + skipped = expected ± 0.5 %; every gap > 1 interval is explained by `skipped.csv` or an `events.csv` entry (pause, restart, clock set); diagnose.sh "Gaps today" never WARNs without an explanation.
- **Record:** expected, actual, skipped, unexplained gaps (list).

#### SOAK-02 Disk use per day vs estimate
- **Steps:** `$ du -sm ~/trellis-data/20??-??-??/ | tail -8`; **Status → Disk use (estimate)**; diagnose.sh "Disk days left".
- **PASS:** measured MB/day within ± 30 % of the BOM estimate for the interval and photo count (JPEG only: ≈ 3–5 MB × photos/day, e.g. 0.43–0.72 GB/day at 144/day; with RAW: + 20–25 MB per DNG); the UI estimate within ± 30 % of measured.
- **Record:** MB/day per day, average photo size, DNGs/day, days remaining.
- **If it fails →** update `hardware/BOM.md` storage section.

#### SOAK-03 Temperatures over the week
- **Steps:** plot `soak_thermal.csv`.
- **PASS:** max < 80 °C; throttled 0x0 throughout.
- **Record:** min/mean/max SoC °C, room temperature range.

#### SOAK-04 Errors in the journal ★
- **Steps:** `$ journalctl -u trellis-cam --since "7 days ago" -p warning --no-pager | sort | uniq -c | sort -rn | head -30`; `$ systemctl show -p NRestarts trellis-cam`; same for `trellis-ble`; `$ journalctl -k --since "7 days ago" | grep -iE 'mmc|ext4|oom|under-voltage|brcmf'`.
- **PASS:** no ERROR/exception from trellis-cam; NRestarts = 0 (apart from deliberate reboots); no kernel storage, OOM or under-voltage errors.
- **Record:** counts by message; NRestarts.

#### SOAK-05 Daily diagnose.sh
- **PASS:** 7/7 runs with exit code 0; WARNs explained.
- **Record:** list of WARNs per day; bundles kept.

#### SOAK-06 Memory over time
- **Steps:** service RSS at start, day 3, day 7; `free -m` each day.
- **PASS:** RSS growth ≤ 20 % over 7 days and no steady climb; MemAvailable ≥ 300 MB.
- **Record:** RSS values.

#### SOAK-07 Clock drift over the week
- **Steps:** daily, compare **Status → Pi clock** with a phone synced to network time, **before** the UI corrects it (look at the "differs from this phone by … s" / "agrees" notice).
- **PASS:** drift ≤ 2 s/day with the RTC battery (no corrections needed); without NTP the UI's correction is logged each time.
- **Record:** drift per day; `clock_set` events.

#### SOAK-08 Phone visits don't disturb the schedule
- **Steps:** on 3 days, use live view + a ZIP download for ~10 min across a scheduled slot.
- **PASS:** that slot's capture is on time (± 5 s) and complete.
- **Record:** slot times vs actual.

### Phase 9: Desktop pipeline on real data

Run from the `desktop` folder with `$py = "..\.venv\Scripts\python.exe"`. Use the Phase 8 data (copied without stopping the soak, via Option A).

#### DSK-01 Copy via day ZIPs ★
- **Steps:** **Gallery** → a day → **ZIP** on the laptop (Chrome) and on a phone (Safari, Chrome); **ZIP + RAW** for one day with DNGs. Extract with Windows Explorer and 7-Zip.
- **PASS:** ZIPs open; JPEG count = that day's rows in `captures.csv`; `_meta/` contains `captures.csv`, `skipped.csv`, `events.csv`; DNGs only in the +RAW ZIP.
- **Record:** ZIP size, download time, counts; macOS Archive Utility result if a Mac is available (TROUBLESHOOTING.md §5.5: unverified).

#### DSK-02 Copy via scp
- **Steps:** `PS> scp -r USER@10.42.0.1:trellis-data D:\plantcam\proto-01` (hotspot) and over the lab Wi-Fi.
- **PASS:** file count = Pi count (`$ find ~/trellis-data -name '*.jpg' -not -path '*/.thumbs/*' | wc -l`); `check_data.py` clean.
- **Record:** MB/s on each network.

#### DSK-03 Render 4K with defaults ★
- **Steps:** `& $py -m trellis_render D:\plantcam\proto-01 --dry-run`, then `& $py -m trellis_render D:\plantcam\proto-01 -o proto01.mp4 --report proto01.csv`.
- **PASS:** dry run counts match (photos found; dark ones dropped by `--min-brightness 10`); MP4 3840×2160, 30 fps, plays in VLC and the Windows player; no RAM error; runtime recorded.
- **Record:** frames used/dropped, runtime, peak RAM (Task Manager), file size.
- **If it fails →** TROUBLESHOOTING.md §9.

#### DSK-04 `--triggers schedule`
- **Steps:** `& $py -m trellis_render D:\plantcam\proto-01 -o sched.mp4 --triggers schedule --report sched.csv`
- **PASS:** every manual test shot (trigger `manual`) is dropped; frame count = scheduled captures (minus dark).
- **Record:** counts.

#### DSK-05 Deflicker smooth / flat / off
- **Steps:** render 1 day with `--deflicker smooth`, `flat`, `off` (`--start/--end` the same day).
- **PASS:** `smooth` removes frame-to-frame jumps but keeps day/night; `flat` constant brightness; `off` unchanged; report gains plausible (0.5–2.0).
- **Record:** verdict per mode, gain range from the report.

#### DSK-06 Stabilisation report
- **Steps:** look at `dx`, `dy`, `angle_deg` and the alignment column in `proto01.csv`. Then tap the mount once during a test capture day (or between two Capture now) and re-render.
- **PASS:** on a rigid mount |dx|, |dy| ≤ 3 px and |angle| ≤ 0.2° for ≥ 95 % of frames, alignment succeeded on ≥ 98 %; the tap shows as a step that the video corrects.
- **Record:** percentiles of dx/dy, failures.
- **If it fails →** TROUBLESHOOTING.md §9.5.

#### DSK-07 RAW files are ignored by the renderer
- **Steps:** render a folder that contains `.dng` files (PI5_FEATURES: "verify").
- **PASS:** DNGs neither used nor crash the renderer; report lists only JPEGs.

#### DSK-08 Dashboard in a real browser ★
- **Steps:** `& $py -m trellis_dashboard D:\plantcam` in **Chrome** and one of **Edge/Firefox**:
  1. Library lists the dataset; **Rescan** works.
  2. **Review:** step through frames; charts (brightness, exposure, gain, colour temperature, lux, sensor temperature, lens position, colour gains): **hover** tooltips, **click** jumps to the frame, **drag-zoom** and reset; gaps and **lights off (skipped)** periods shown; sidecar panel.
  3. **Compare:** side by side, swipe, blend, difference.
  4. **Crop on current frame**: draw a crop; values in full-res px.
  5. **Measure scale** on the scale bar (120 mm) → px/mm matches IMG-01; **Measure distance**.
  6. **Notes:** add a note and tag; reload; **Export CSV**; `annotations.json` written.
  7. **Render:** start a job with the crop; **Render status**; the MP4 appears under **Videos**; only one job at a time.
- **PASS:** every step works with no console errors (F12); data match the CSVs.
- **Record:** browser versions, any broken interaction.
- **If it fails →** TROUBLESHOOTING.md §10.

#### DSK-09 RIFE interpolation (optional)
- **Steps:** `--rife <path to rife-ncnn-vulkan>` on a short range (README Status: untested).
- **PASS:** video produced; record speed. `N/A` if RIFE isn't installed.

#### DSK-10 SAM 3.1 run with real weights on a real tray
- **Purpose:** the SAM backend has only run with random weights and synthetic frames (`desktop/trellis_segment/README.md`, *Speed and memory*; `tests/test_segment_sam3.py`).
- **Pre:** `.venv-sam` (Python 3.12) installed; the user accepted the licences for `facebook/sam3.1` and `facebook/sam3` and ran `.venv-sam\Scripts\hf auth login` **themselves** (the tools never do this); a Phase 7/8 dataset with a `tray.yaml` and a `scale.json`.
- **Steps:** `PS> ..\.venv-sam\Scripts\python -m trellis_segment D:\plantcam\proto-01 --backend sam3 --limit 20 --overlays 1 --layout tray.yaml`. Look at `_analysis/segment/run.json` (`model.model`, `model.load_notes`, timings, peak VRAM) and the overlays. Also run it once from the dashboard (**Plants → Run segmentation**).
- **PASS:** runs without error; `run.json` → `model.model` is `sam3.1` (or `sam3` with a load note explaining the fallback); every seedling in the tray found in ≥ 18 of 20 frames; IDs stable from frame to frame; no false plants on bare soil in more than 1 frame; model time per frame recorded (README estimate ~25–30 s on a GTX 1650 with real weights).
- **Record:** model used, s/frame, peak VRAM, missed / extra plants per frame, prompts and `--score`.
- **If it fails →** TROUBLESHOOTING.md §18.1–18.4.

#### DSK-11 Segmentation accuracy vs hand-annotated masks (5 frames)
- **Purpose:** check the masks against a human before trusting `plants.csv` (`desktop/trellis_segment/README.md`, *Validating against hand annotation*; the README asks for 10–20 frames before accepting a method for an experiment, this prototype check uses 5).
- **Steps:**
  1. Pick 5 frames: early (cotyledons), middle, late, one with touching plants, one under different light.
  2. Annotate plant outlines by hand (CVAT, Labelme or GIMP) as full-resolution binary PNGs.
  3. Compare with `_analysis/segment/masks/<day>/<stem>.png` for **both** backends (`color` and `sam3`): per plant IoU and area ratio, and the plant count per frame (README snippet).
- **PASS:** for the better backend: median IoU ≥ 0.8 and area error within ± 10 % on the frames not flagged `touching` / `merged`; plant count correct on ≥ 4 of 5 frames.
- **Record:** table frame × backend × (median IoU, area error, count error); annotation time.
- **If it fails →** tune prompts / `--score` / `--tile` or the colour thresholds (README *Accuracy caveats*); TROUBLESHOOTING.md §18.4; decision "Segmentation backend".

### Phase 10: Documentation check

Run on the docs at the commit under test. Log every wrong or unclear step as an S4 issue (S2 if following it breaks something).

#### DOC-01 Follow BUILD.md literally
- **Steps:** the field user builds (or re-does) sections 4–6 on a **spare microSD**, reading nothing else. The tester only observes and notes.
- **PASS:** a working camera with hotspot and calibration, without help; every deviation logged.
- **Record:** time per section, list of problems.

#### DOC-02 Quick start card
- **Steps:** print `docs/quickstart/quickstart-card.pdf` (check it prints at A-size without clipping). A person who hasn't seen the camera follows it: power on, join the Wi-Fi (the setup wizard opens), work through the wizard's 10 steps including **Set colour & lock**, swap the USB stick with **Eject USB stick**, react to a storage alert, shut down (with the power button), Bluetooth on.
- **PASS:** first live view ≤ 10 min after power-on; every label on the card exists in the UI; the Pi 5 steps (USB-C, power button, LED) match reality (quick-start notes list these as unverified).
- **Record:** time, stuck points.

#### DOC-03 Pi 5 accuracy of USER_MANUAL.md and TROUBLESHOOTING.md
- **Steps:** check the Pi 5-specific statements against the results: LED meanings and the power button (TROUBLESHOOTING.md §1.3.1–1.3.2; the halted LED colour is marked unverified there), "What's in the box" (USER_MANUAL.md, maintainer note 2), boot times, photo size (note 4), iOS sheet behaviour (note 5), power button.
- **PASS:** list of corrections filed.

#### DOC-04 CALIBRATION.md sign-off checklist
- **Steps:** go through §10.1 with the real camera and Appendix A (per-experiment log).
- **PASS:** every item can be done and recorded; warm-up figure updated from CAM-15.

#### DOC-05 Cross-references and open TODOs
- **Steps:** check `BUILD.md` §10 "TODO-verify" (HQ README), `hardware/BOM.md` §9, `hardware/ORDERING.md` "Unverified items": update each item this plan has now verified.
- **PASS:** each item closed or carried into the next plan.

### Phase 11: USB stick storage (plug-and-play)

**Setup:** default install (USB storage on, no `--no-usb-storage`); sticks as in 1.4, **without** a volume label. Watch `$ tail -f ~/trellis-data/events.csv` (or the stick's `events.csv` under `/media/trellis-usb/…`) and the **Status** tab. Interval 60 s for these tests. Background: USER_MANUAL.md §7.5, TROUBLESHOOTING.md §14.

#### USB-01 Any stick, no name, no formatting ★
- **Steps:** plug in the new Ultra Fit 256 GB exactly as it came (exFAT from the factory, any or no label). Wait 30 s. Repeat with the second stick formatted FAT32 and with no volume label.
- **PASS:** each stick is mounted under `/media/trellis-usb/<UUID>` and used without any label or setup; `usb_detected` and `usb_selected` in `events.csv`; **Status → USB** shows the stick, its free space and days left; the next photo lands on the stick (sidecar `storage: "usb"`, `volume.uuid` = the stick); diagnose.sh USB checks PASS.
- **Record:** file system, label (none), time from plug-in to "in use", days-left estimate.
- **If it fails →** TROUBLESHOOTING.md §14.1, §14.3.

#### USB-02 Two sticks: the one with the most free space is chosen
- **Steps:** with the camera running and no stick in, plug in the smaller stick and the 256 GB stick at the same time (or within 10 s). Then, while one is active, plug a third (or re-plug the larger one) to check it does **not** take over.
- **PASS:** the stick with the most free space becomes active (`usb_selected` lists both with free space and the reason); a stick plugged in later does not take over (default `prefer_new_larger: false`); each stick has its own **Eject** button on the Status card.
- **Record:** the `usb_selected` row; which stick got the photos.
- **If it fails →** TROUBLESHOOTING.md §14.9.

#### USB-03 Failover when the active stick is removed ★
- **Steps:** two sticks in, captures every 60 s. (a) **Eject USB stick** on the active stick, then pull it. (b) Later, pull the new active stick **without** ejecting, between two captures. (c) Pull the last stick so none is left.
- **PASS:** (a) and (b): the next photo goes to the remaining stick (`usb_switched` with from/to/reason, `usb_removed` or `usb_lost`); no slot missed; no corrupt file on the pulled stick (check it on the laptop with `check_data.py`, at most the photo being written lost in (b)); (c) photos go to the SD card (`fallback: sd`), banner "USB stick missing, saving to SD", RAW still saved while the SD reserve allows.
- **Record:** events rows; slots around each pull; files on each stick vs `captures.csv`.
- **If it fails →** TROUBLESHOOTING.md §14.2, §14.6.

#### USB-04 SD photos move to a stick automatically ★
- **Steps:** after USB-03 (c), let ≥ 10 photos (with DNGs) collect on the SD card. Plug a stick back in. Watch **Status** and `events.csv`; keep the 60 s schedule running during the move.
- **PASS:** `usb_migrate_start` then `usb_migrate_done` (or `usb_migrate_partial` with a reason if the stick is too small); every SD photo, DNG and sidecar is now on the stick (sidecar has a `migrated` block with verified hashes) and gone from the SD card; their `captures.csv` rows are merged into the stick's `captures.csv`; no scheduled capture delayed by more than a few seconds (`capture_delayed` rows, if any, noted); diagnose.sh "Pending migration" no longer WARNs.
- **Record:** number moved, duration, any `capture_delayed`.
- **If it fails →** TROUBLESHOOTING.md §14.7.

#### USB-05 Full / nearly-full alerts in the web UI and over Bluetooth ★
- **Steps:**
  1. Use the small stick, filled with dummy files until less than 1 day of capture (at the current settings, RAW included) or less than 5 % is free. Make it the only stick.
  2. Check the web UI on a phone: every page (camera tabs, `/setup`, `/calibrate`) shows the amber **USB stick nearly full** banner; the page title gets "⚠".
  3. Read the BLE **Status** characteristic (`a5520003-…`) in nRF Connect: it carries the alert (`w:` prefix for a warning).
  4. Fill the stick until it reaches `min_free_mb`: red **USB stick full** banner with what the camera did (SD fallback, RAW paused); BLE status with the `!:` prefix. With a second stick in: "switched to stick …".
  5. Free space (or plug in an empty stick): the alert clears and a green **Resolved** notice shows once.
- **PASS:** banners and texts as in TROUBLESHOOTING.md §14.10; BLE status shows the alert while it is active and drops it when resolved; `events.csv` has one `usb_nearly_full` / `usb_full` row per episode (not one per poll) and `usb_full_resolved`; `/api/status` → `storage.alerts` matches; no photo lost (they went to the other stick or the SD card).
- **Record:** banner texts, BLE status strings, events rows, time from threshold to banner.
- **If it fails →** TROUBLESHOOTING.md §14.4, §14.10.

### Phase 12: Measurement calibration wizard

**Setup:** camera at the final height from Phase 7, focus locked, RAW on. Printed checkerboard (9 × 6 inner corners, square measured), the 120 mm scale bar, the ColorChecker and a flat-field sheet (`docs/calibration/TARGETS.md`). Run the wizard at `http://10.42.0.1/calibrate` (**Status → Measurement calibration**), copy `_calibration/<session>/` into the dataset folder and compute on the laptop: `PS> ..\.venv\Scripts\python.exe -m trellis_calib "D:\plantcam\proto-01\_calibration\<session>" --square-mm <measured> --bar-mm <measured>`. Open the `report.html` it writes. Background: CALIBRATION.md, TROUBLESHOOTING.md §17.2–17.4.

#### CAL-01 Lens distortion: checkerboard reprojection RMS < 0.5 px ★
- **Steps:** in step 2 of the wizard take 10–20 checkerboard shots covering every zone of the frame (corners included, some tilted). Compute the profile.
- **PASS:** `report.html` / `calibration_profile.json`: reprojection RMS **< 0.5 px** (`RMS_PASS`), ≥ 10 views used, board coverage including the corners; no "above the 0.5 px target" warning; a straight edge (tray rim) is straight in an undistorted frame.
- **Record:** RMS, number of views used, coverage %, the model (`--model`).
- **If it fails →** TROUBLESHOOTING.md §17.3 ("High reprojection error"); retake blurred shots.

#### CAL-02 Scale: px/mm against a steel ruler
- **Steps:** wizard step 1 with the scale bar at plant height. Then lay a steel ruler on the tray at plant height, at the centre and at a corner; **Capture now**; measure 100 mm of the ruler in pixels on the undistorted frame (dashboard **Measure distance** with the profile applied, or any viewer).
- **PASS:** profile px/mm within ± 1 % of the ruler at the centre, ± 2 % at the corner (after distortion correction); the scale-shot heights agree (no "px/mm did not grow with height" warning).
- **Record:** profile px/mm, ruler px/mm (centre, corner), height.
- **If it fails →** TROUBLESHOOTING.md §17.3 (scale messages); give the measured `--bar-mm`.

#### CAL-03 Colour: ΔE00 after correction
- **Steps:** wizard step 3 with the ColorChecker filling a good part of the frame, no glare, under the experiment light. Compute.
- **PASS:** mean CIEDE2000 after correction **≤ 3.0** (`DE_PASS`; 3–6 = warn), leave-one-out ΔE reported; ≥ 10 unclipped patches measured.
- **Record:** mean / max ΔE before and after, leave-one-out mean, model chosen (3×3 or root-polynomial), JPEG or DNG source.
- **If it fails →** TROUBLESHOOTING.md §17.3 (colour messages); lower the exposure, remove glare.

#### CAL-04 Focus-lock warning and validity ★
- **Steps:**
  1. With auto-adjust focus on `daily` (the default), open `/calibrate`: the warning about the daily refocus and the **Lock focus for measurement** button must show. Press it.
  2. Check `events.csv` (`calibration_focus_lock`), **Settings → Automatic adjustment → Focus** = `locked`.
  3. After computing the profile, run **Recalibrate now** (or change the lens position) and then `PS> ..\.venv\Scripts\python.exe -m trellis_calib --status D:\plantcam\proto-01`.
- **PASS:** warning shown while focus is `daily` and gone after the button; the event is logged; after the refocus `--status` reports `validity: invalid` with "camera moved or refocused at …"; frames before the event still use the profile.
- **Record:** warning text, event row, `--status` output before and after.
- **If it fails →** TROUBLESHOOTING.md §17.2, §17.4.

---

## 3. Exit criteria and decisions

### 3.1 Must-pass list (prototype sign-off)

All of these must be **PASS** (or `N/A` where stated) at the same configuration tag:

| Area | Tests |
|---|---|
| Parts | INC-02 |
| Mechanics | FIT-06, FIT-07, FIT-08, FIT-12 (at least one mount type), FIT-15, FIT-16, FIT-18; FIT-05 only for a 38 mm stub build |
| Bring-up | BRG-04, BRG-07 |
| Camera | CAM-02, CAM-03, CAM-05, CAM-07, CAM-08, CAM-12, CAM-13, CAM-18 |
| Network | NET-01, NET-02, NET-03, NET-04, NET-07, NET-11, NET-14, NET-15 |
| Power/time | PWR-04, PWR-05, PWR-06, PWR-07; PWR-01 + PWR-02 if the RTC battery is fitted |
| Thermal | THM-03 (closed case, passive), THM-05 |
| Imaging | IMG-06 |
| Soak | SOAK-01, SOAK-04 |
| Desktop | DSK-01, DSK-03, DSK-08 |
| USB storage | USB-01, USB-03, USB-04, USB-05 |
| Calibration | CAL-01, CAL-04 |

Also required: no open **S1** issue; every **S2** issue has a fix or a documented workaround; `results_template.csv` complete (no empty `result` cells).

### 3.2 Decisions to make after testing

| Decision | Options | Evidence |
|---|---|---|
| Cooling | Passive heatsink (default) vs official Active Cooler (`cooling = "active"`, reprint) | THM-01–05, SOAK-03, ambient of the real site |
| PSU | Keep 15 W vs 27 W | PWR-07, BRG-03 |
| Camera cable | 200 mm folded, same-side (current) vs opposite-side with a half-twist vs 38 mm stub | FIT-15, FIT-16, FIT-17, BRG-04, INC-04 |
| Case changes | `sd_gap`/scoop, `prong_t`/`prong_gap`, `tol`, standoffs, LED hole, `fpc_w`, label faces, any measured dimension | INC-05, FIT-01–18, MNT-01–04 |
| Camera for 1 m | Wide at 30–40 cm (recommended) vs standard CM3 at 55–60 cm vs HQ + 2.8–12 mm at 1 m | IMG-01–05 (px/mm, distortion, coverage), user's required resolution per seedling |
| Default averaging N | 1 / 4 / 8 | CAM-12 (noise ratio, time, RAM), THM-03 |
| RAW `every_n` | off / 1 / 6 / other | CAM-13, SOAK-02 (disk/day), research need |
| Dark-skip defaults | `min_brightness` 10 / `min_lux` 5 vs measured; lux test on/off | IMG-06 |
| Interval | 10 vs 15 min (or other) | IMG-10, SOAK-02, growth speed |
| RTC battery | Optional vs mandatory for research units | PWR-02, PWR-03, SOAK-07 |
| Warm-up time before calibration | 30 min (current text) vs measured | CAM-15 |
| Live-view settings | 1280×720 vs smaller lores | CAM-04, THM-02, NET-06 |
| OS release | Bookworm only vs newer allowed | BRG-09 |
| USB stick | Ultra Fit 256 GB (current) vs FIT Plus vs 128 GB; RAW every photo vs every 6th | USB-01–05, CAM-13, SOAK-02 |
| Auto-adjust defaults | WB/exposure `locked` + focus `daily` (current) vs focus `locked` for measurement runs | CAM-17, CAM-18, CAL-04, IMG-09 |
| Segmentation backend | colour (`.venv`) vs SAM 3.1 (`.venv-sam`) | DSK-10, DSK-11 |

---

## 4. Issue logging

### 4.1 How to file a finding

1. Set the test row's `result` to FAIL (or BLOCKED) in `results_template.csv` and put the issue link in `issue_link`.
2. Collect a support bundle right away, before rebooting: `$ sudo bash /opt/trellis-cam/diagnose.sh` (writes `~/trellis-diag-<hostname>-<UTC>.tar.gz`; secrets are redacted, but open it and check before sharing). `--quick` if the camera probe hangs.
3. Open an issue in the team tracker with:
   - **Title:** `[<test ID>] <short symptom>`, e.g. `[CAM-02] red and blue swapped in saved JPEGs`
   - **Config tag** (section 1.2) and the software version/commit
   - **Steps to reproduce**, **expected** (the PASS criterion), **actual** (with numbers)
   - **Attachments:** the diagnose bundle; sample JPEG + sidecar; relevant `journalctl -u trellis-cam` excerpt; photos of hardware issues
   - **Severity** (4.2) and a **workaround** if known
4. Re-test after the fix and add a new row (same test ID, new date and config tag). Don't overwrite the failed row.

### 4.2 Severity levels

| Level | Meaning | Examples | Blocks sign-off |
|---|---|---|---|
| **S1 Blocker** | Data loss or corruption, wrong data that looks right, safety risk, unit unusable | Corrupt JPEGs after a power cut; red/blue swap; wrong timestamps without a flag; thermal shutdown; battery overheating | Yes |
| **S2 Major** | A feature doesn't work; a workaround exists | Captive popup never appears; averaging OOM at N=8; microSD can't be removed without opening the case | Yes, unless a workaround is documented and accepted by the test lead |
| **S3 Minor** | Works, but degraded or awkward | Live view 3 fps; slow ZIP; loose GoPro fit with one brand | No |
| **S4 Cosmetic / docs** | Wording, labels, docs out of date | A UI label differs from the manual; LED table is Zero-only | No |

---

## Appendix A: helper snippets

Save the Python scripts outside the repo (e.g. `%USERPROFILE%\trellis-test-tools\`) and run them with the desktop venv (`..\.venv\Scripts\python.exe` has Pillow, numpy and OpenCV). Coordinates `x y w h` are in full-resolution pixels; read them from the dashboard crop tool or an image viewer.

### A.1 Picamera2 API surface (on the Pi, service stopped)

```bash
sudo systemctl stop trellis-cam
python3 - <<'EOF'
from picamera2 import Picamera2, MappedArray
p = Picamera2()
print("Model:", p.camera_properties.get("Model"), "PixelArraySize:", p.camera_properties.get("PixelArraySize"))
c = p.camera_controls
for k in ("AeEnable", "ExposureTimeMode", "AnalogueGainMode", "AwbEnable", "AfMode", "LensPosition"):
    print(k, k in c)
for m in p.sensor_modes:
    print("mode", m.get("size"), m.get("format"), m.get("fps"))
print("helpers.save_dng:", hasattr(p.helpers, "save_dng"))
p.close()
EOF
sudo systemctl start trellis-cam
```

### A.2 `patch.py`: mean RGB of a region (colour order, brightness)

```python
import sys, numpy as np
from PIL import Image
img = Image.open(sys.argv[1]).convert("RGB")
a = np.asarray(img, dtype=float)
if len(sys.argv) >= 6:
    x, y, w, h = map(int, sys.argv[2:6]); a = a[y:y + h, x:x + w]
px = a.reshape(-1, 3)
print("mean R,G,B =", px.mean(0).round(1), " std =", px.std(0).round(2), " luma =", round(float(px.mean()), 1))
```

### A.3 `clip.py`: clipped-pixel percentages (same thresholds as the camera)

```python
import sys, numpy as np
from PIL import Image
a = np.asarray(Image.open(sys.argv[1]).convert("RGB"))
print(f"ClippedHigh {(a >= 250).any(-1).mean() * 100:.2f} %   ClippedLow {(a <= 5).all(-1).mean() * 100:.2f} %")
```

### A.4 `noise.py`: temporal noise from two frames of a static flat region

```python
import sys, numpy as np
from PIL import Image
a_p, b_p = sys.argv[1], sys.argv[2]
x, y, w, h = map(int, sys.argv[3:7])
crop = lambda p: np.asarray(Image.open(p).convert("L"), dtype=float)[y:y + h, x:x + w]
a, b = crop(a_p), crop(b_p)
print(f"mean {a.mean():.1f}/{b.mean():.1f}   noise sigma = std(a-b)/sqrt(2) = {(a - b).std() / 2 ** 0.5:.3f} DN")
```

Use the same region for N = 1, 4, 8; ratio = σ(N=1) / σ(N).

### A.5 `check_data.py`: integrity after power cuts / copies

```python
import sys, json, csv, pathlib
from PIL import Image
root = pathlib.Path(sys.argv[1]); bad = []; n = 0
for jpg in sorted(root.glob("20??-??-??/*.jpg")):
    n += 1
    try:
        with Image.open(jpg) as im: im.load()
    except Exception as e: bad.append(f"JPEG {jpg.name}: {e}")
    try: json.loads(jpg.with_suffix(".json").read_text(encoding="utf-8"))
    except Exception as e: bad.append(f"sidecar {jpg.stem}.json: {e}")
for sc in root.glob("20??-??-??/*.json"):
    if not sc.with_suffix(".jpg").exists(): bad.append(f"orphan sidecar {sc.name}")
for dng in root.glob("20??-??-??/*.dng"):
    if dng.stat().st_size < 20_000_000: bad.append(f"small DNG {dng.name} ({dng.stat().st_size} B)")
for name in ("captures.csv", "skipped.csv", "events.csv"):
    p = root / name
    if p.exists():
        try: rows = list(csv.DictReader(open(p, newline="", encoding="utf-8"))); print(f"{name}: {len(rows)} rows")
        except Exception as e: bad.append(f"{name}: {e}")
tmp = sorted(p.name for p in root.glob(".capture-tmp*"))
print(f"{n} JPEGs; leftover temp files (harmless): {tmp or 'none'}")
print("\n".join(bad) or "no problems found")
```

### A.6 `checker.py`: checkerboard square size at the detected corners

```python
import sys, cv2, numpy as np
img = cv2.imread(sys.argv[1], cv2.IMREAD_GRAYSCALE); sq = float(sys.argv[2])  # measured square size in mm
ok, c = cv2.findChessboardCorners(img, (9, 6), cv2.CALIB_CB_ADAPTIVE_THRESH + cv2.CALIB_CB_NORMALIZE_IMAGE)
if not ok: sys.exit("checkerboard (9x6 inner corners) not found")
c = cv2.cornerSubPix(img, c, (11, 11), (-1, -1), (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.01)).reshape(6, 9, 2)
d = np.concatenate([np.linalg.norm(np.diff(c, axis=1), axis=2).ravel(), np.linalg.norm(np.diff(c, axis=0), axis=2).ravel()])
print(f"board centre at px {c.mean((0, 1)).round(0)}; square {d.mean():.2f} px (min {d.min():.2f}, max {d.max():.2f}) = {d.mean() / sq:.3f} px/mm")
rows = [np.abs(np.cross(r[-1] - r[0], r - r[0]) / np.linalg.norm(r[-1] - r[0])).max() for r in c]
print(f"max deviation of a corner row from a straight line: {max(rows):.2f} px")
```

Run it on a photo with the board at the centre and one with the board in a corner; compare px/mm and the row bow.

### Addendum: height-corrected area (side-view heights)

#### HGT-01 Corrected area of a raised leaf against a hand measurement
- **Steps:** cut a flat leaf (or a green paper shape) and measure its area by hand: lay it on mm graph paper or next to a ruler, or scan it at a known dpi. Put it on the tray **on the soil** and then **raised on a block at 2 heights** (for example 30 mm and 60 mm, measured with a ruler from the soil to the leaf). Take a frame at each height (**Capture now**) and one side-view phone photo with a ruler at each height. Run `python -m trellis_segment <dataset> --camera-height-mm <D>` (or use a two-height calibration profile), mark the side-view photos on the dashboard **Heights** page, then click **Apply to plant areas**.
- **PASS:** `area_mm2_corrected` is within **± 5 %** of the hand area at both heights. The uncorrected `area_mm2` grows with height by about (D / (D − h))², which is +20 % / +46 % at D = 35 cm for 30 / 60 mm (+6 % / +13 % at 1 m). Side-view `height_mm` is within ± 3 mm of the ruler.
- **Record:** D, the hand area, the raw and corrected areas and the measured and side-view heights at each height, and which scale model was used (`run.json` → `heights.scale`).
- **If it fails →** check D (lens to soil, not to the case front), the side-view ruler at the leaf's depth (the base warning) and `scale.json` measured on the soil (`--scale-height-mm` otherwise). See `desktop/trellis_segment/README.md` → *Height correction*.
