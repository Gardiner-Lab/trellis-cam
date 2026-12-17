# Trellis Cam: case for the Pi Zero 2 W (alternative design)

> **This is the original Pi Zero 2 W case, kept as a documented alternative.** The main Trellis Cam case is now the Raspberry Pi 5 design in [`../README.md`](../README.md). Everything in this folder still works on its own: the `.scad` file, the STLs and the previews here are the Zero 2 W versions. The hardware list below is for the Zero build only; the Pi 5 build needs different fasteners (see the Pi 5 README).


This is a parametric OpenSCAD case for a **Raspberry Pi Zero 2 W/WH** and a **Raspberry Pi Camera Module 3** (standard or wide). It has a GoPro-style finger mount and is meant for humid greenhouses. Both parts print without supports in PETG.

| File | What |
|---|---|
| `trellis_case.scad` | The parametric model. Set `part = "body" \| "lid" \| "assembly"`. |
| `body.stl` | Chassis: floor, front wall, camera bosses and bottom GoPro fingers. Already in print orientation (front face down). |
| `lid.stl` | Cover: top, back and sides, with the Pi standoffs, SD slot and power cutout. Already in print orientation (top down). |
| `preview.png` | Assembly cutaway at the lens axis, with placeholder boards, ribbon and the assumed Wi-Fi keep-out zone in red. |
| `preview_section.png` | Orthographic side section of the same assembly. |

The STLs were rendered with OpenSCAD 2021.01 using the default parameters: standard camera, bottom 2-prong mount, window recess, and heat-set inserts everywhere. Both exports are single closed solids.

**Outer size:** 84.6 × 36 × 41.5 mm. The bottom mount adds 16.5 mm below. The Wide camera makes the case 1.3 mm longer.

```
openscad -o body.stl -D 'part="body"' trellis_case.scad
openscad -o lid.stl  -D 'part="lid"'  trellis_case.scad
openscad -o preview.png -D 'part="assembly"' -D cutaway=true trellis_case.scad
```

---

## How it is laid out (and two things the software side must know)

```
        lid (top/back/sides)                         front
  ┌───────────────────────────────────────────────┐
  │ [standoffs]  Pi Zero 2 W, COMPONENT SIDE DOWN │╮ ribbon: one 90° bend, r≈4
  │  header + PiRTC hang below the Pi             ││
  │                                     camera ──►│▐ lens, window recess
  │ vents ═══                       (connector UP)│▐
  │[M3 blk]      floor ribs / vents       [M3 blk]│
  └───────────────────────────────────────────────┘
        body (floor + front wall)       ◯ GoPro fingers
```

* The Pi hangs from the lid ceiling on M2.5 standoffs, component side down. The camera sits below it, on the front wall.
* **The camera is mounted rotated 180° (FPC connector at the top), so the image must be rotated 180° in software.** Set `camera.hflip: true` and `camera.vflip: true` in `config.yaml` (or tap **Turn picture 180°** in the setup wizard). Since 2026-12-17 the software default is `false`, because the Pi 5 case now mounts its camera upright.
  * **Cable orientation, not re-checked:** the Pi 5 prototype build found that its same-side cable delivers the camera connector edge *down* (the Pi 5 case was redesigned). This Zero case uses a different connector (side-entry, contacts toward the Pi PCB) and the 38 mm stub, and its connector-up layout follows from those; the Pi 5 finding doesn't carry over directly. Before closing, check that the camera, hanging from the seated cable lens forward, has its connector edge **up**.
  * rpicam-apps (manual tests): `--rotation 180`
  * Picamera2: `Transform(hflip=1, vflip=1)`

  This orientation gives one gentle 90° ribbon bend. It also puts the contacts the right way round for the standard *same-side* Pi Zero camera cable (22-pin to 15-pin).
* The microSD card faces out of the back wall through a slot with a thumbnail scoop. You can pull the card without opening the case.
* The Pi's ACT LED faces down into the case, so there is **no LED light pipe**. A pipe would have to be ~30 mm long and cross the body/lid joint. The LED is only faintly visible through the vents.

## Parameters (top of the .scad)

| Parameter | Default | Notes |
|---|---|---|
| `cam_variant` | `standard` | `wide` moves the camera 1.32 mm back (its lens is longer) and widens the bore. |
| `window`, `window_d`, `window_t` | `true`, 15, 1.0 | Pocket on the outer front face for a Ø15 × 1 mm protective disc. |
| `mount_pos` | `bottom` | `bottom` puts the fingers on the body, under the lens and flush with the front face. `back` puts them on the lid's back wall, with a 45° gusset so they print. `none` removes them. |
| `mount_prongs` | 2 | 2 is the camera-side standard and fits ordinary 3-prong GoPro clamps, suction cups and arms. 3 is for pairing with a 2-prong arm. |
| `prong_t`, `prong_gap`, `mount_hole_d`, `prong_r` | 3.0, 3.2, 5.2, 7.5 | Drop `prong_t` to 2.9 if a mount is too tight in PETG. |
| `cam_fix`, `pi_fix`, `lid_fix` | `insert` | `selftap` swaps in pilot holes (M2 1.7, M2.5 2.2, M3 2.6). |
| `m2/m25/m3_insert_d`, `_depth` | 3.2/4.0/4.0 mm; 5.0/6.7/6.7 mm | Sized for ruthex inserts (depth = insert length + 1 mm). |
| `with_header_rtc` | `true` | Checks that there is room for the Zero 2 WH header (8.5 mm) plus the Adafruit PiRTC (21.3 × 20 × 13.6 mm) on pins 1–6. |
| `pi_standoff_h` | 5.5 | Ceiling to Pi back face. Clears ~3 mm header solder tails and the 6.7 mm insert holes. |
| `tol` | 0.25 | Body-to-lid clearance per side. |
| `wall`, `top_t`, `floor_t`, `front_t` | 2, 2, 2, 3 | |
| `cable_r` | 4 | Ribbon bend radius. The case length and height follow from it. |
| `explode`, `cutaway`, `show_keepout` | 0, false, true | Assembly view only. |

Everything else (case size, camera position, boss lengths, aperture) is derived from the board dimensions. Several `assert()`s stop the render if a change breaks something:
* a fastener lands in the Wi-Fi keep-out zone
* an insert hole is deeper than its boss
* the header/RTC stack no longer fits

## Printing

* **Material:** PETG. 0.2 mm layers, 3–4 perimeters (walls are 2–3 mm, so they end up nearly solid), 25–30 % infill.
* **Supports:** none. **Brim:** 3–5 mm is recommended for the body, which stands 85 mm tall on its front face.
* **Body:** `body.stl` prints front face down.
  * The camera bosses and the floor plate grow straight up.
  * The GoPro fingers stand on the bed with their flat edge down.
  * The floor slots, the 45° lens cone and the 0.8 mm window shoulder are all within normal overhang/bridge limits.
* **Lid:** `lid.stl` prints top down.
  * The Pi standoffs grow up from the bed.
  * The M3 screw blocks have 45° tops.
  * The side vent slots run through the wall at 45°.
  * The SD slot (13 mm) and the power cutout (12.5 mm) are short bridges.
* PETG tends to string. Clear the vent slots and the bore with a hobby knife.
* **Fit check:** the lid should drop over the body with light friction. If it is tight, raise `tol` to 0.3–0.35.

## Hardware list (reconciled with [`../../BOM.md`](../../BOM.md) and [`../../ORDERING.md`](../../ORDERING.md))

**Fastener standard:** every case joint (lid, body, printed accessories) uses **M3** (ruthex M3 × 5.7 inserts, Ø4.0 × 6.7 holes; A2 screws). Smaller sizes appear only where a board's own mounting holes dictate them: Camera Module 3 Ø2.2 → M2, Pi 5 Ø2.7 → M2.5, HQ Camera Ø2.5 → M2.5. Never drill board holes out (the pads are the ground ring). The GoPro mount stays **M5**, the GoPro-accessory standard. New parameters and parts must follow this.


| Qty | Part | Where | Hole in print |
|---|---|---|---|
| 4 | **ruthex M2 × 4** heat-set insert (RX-M2x4, OD ≈3.6) | camera bosses (body) | Ø3.2 × 5.0 deep |
| 4 | **M2 × 5** pan/cheese-head machine screw (ISO 7045/1207, A2 stainless) | camera PCB → bosses | – |
| 4 | **ruthex M2.5 × 5.7** heat-set insert (RX-M2.5x5.7, OD ≈4.6) | Pi standoffs (lid) | Ø4.0 × 6.7 deep |
| 4 | **M2.5 × 6** pan-head machine screw (A2) | Pi PCB → standoffs (heads on the component side) | – |
| 4 | **ruthex M3 × 5.7** heat-set insert (RX-M3x5.7, OD ≈4.6) | lid screw blocks | Ø4.0 × 6.7 deep |
| 4 | **M3 × 8** button-head screw (ISO 7380, A2) | from under the floor into the lid blocks | floor clearance Ø3.4 |
| 1 | **M5 GoPro thumb screw** (M5 × ~20–25 mm), or **M5 × 25 DIN 912** + **M5 nyloc nut** | GoPro fingers ↔ mount | Ø5.2 |
| 1 | Pi Zero camera cable, 22-pin → 15-pin, **same-side contacts**, shortest available (~38–60 mm ideal, e.g. a 38 mm "stub" Zero cable; up to ~150 mm can be folded behind the camera; the official 200 mm cable is longer than needed) | | |
| 1 | *(optional)* Ø15 × 1 mm clear acrylic or cover-glass disc + clear neutral-cure silicone or UV glue | front window pocket | Ø15.4 × 1.2 deep |
| – | *(optional)* small silica-gel sachet | under the Pi | |

Use stainless (A2) screws in a greenhouse.

* **Self-tap variants** (`*_fix = "selftap"`): skip the inserts and use M2 × 6, M2.5 × 6 and M3 × 8 self-tapping screws for plastics instead.
* **Thumb screws:** standard GoPro thumbscrews come with most mounts, and the 3-prong mount holds the nut.

## Assembly

1. **Inserts:** press in the heat-set inserts with an iron at ~230 °C (PETG). Go straight and stop flush: 4 in the camera bosses, 4 in the lid standoffs, 4 in the lid blocks.
2. **Window (optional):** glue the disc into the front pocket with a thin bead of clear silicone. Let it cure before fitting the camera so vapour doesn't fog the lens.
3. **Camera:** fit the 15-pin end of the cable to the camera first, contacts toward the camera PCB. Then place the camera **connector edge up**, lens through the bore, and fasten it with 4 × M2 × 5. Do not overtighten; the PCB is thin.
4. **Pi:** turn the lid upside down. Lay the Pi on the standoffs with its component side (header, RTC, SD) facing you and the SD end at the back wall slot. Fasten with 4 × M2.5 × 6.
   * Fit the PiRTC and coin cell before this step, while the header is accessible.
   * Do not insert the SD card yet.
5. **Ribbon:** connect the 22-pin end to the Pi CSI connector, contacts toward the Pi PCB.
6. **Close:** hold the lid above the body and lower it on. The ribbon should fall into a single downward bend behind the camera; tuck any slack into the empty space behind the camera. Fasten from underneath with 4 × M3 × 8.
7. **SD card:** push the microSD card in through the back slot until it seats. To remove it, grip the exposed edge with a thumbnail using the scoop.
8. **Power:** plug micro-USB power into the side cutout. It is the port nearer the front; the cutout leaves room for an ~12 × 8 mm plug overmold.
9. **Mount:** attach a GoPro mount with the M5 thumb screw. In wet sites, face the side vents and the power plug downward or sideways, not up.

## Ventilation and humidity

* **Intake:** 20 slots in the floor (2 × 8 mm). These also drain condensation.
* **Exhaust:** angled slots in both side walls, a low row and a high row at Pi level, for chimney flow.
  * Each side slot rises 45° from outside to inside, so there is no straight line of sight and water runs outward.
  * There are no vents in the top, and the power-side high row is left out around the cutout.
* The body and lid nest with `tol` clearance and are not sealed. For very wet sites, add a bead of silicone or a foam gasket on the floor perimeter, and a silica-gel pack.
* Expect fogging on the inside of the window when temperatures swing. The vents help; an anti-fog wipe on the window helps more.

## Wi-Fi

* The Pi's PCB antenna runs the hotspot.
* **Assumed keep-out zone:** the connector edge of the board between the mini-HDMI and USB-OTG ports (Pi coordinates x 17–39, y 0–9). This is where the antenna sits on the Zero W.
* **Clear of that zone:** all metal (inserts, screws, M5 bolt). The `assert()` checks this with a 3 mm margin. The nearest metal is the Pi's own mounting holes, more than 10 mm away.
* Only plastic and vent slots are near the antenna. Don't mount the case directly against a metal bracket on that side (the power-port side).

## Dimensions: verified vs assumed

**Verified against official Raspberry Pi mechanical drawings** (Zero 2 W drawing RP-008358; Camera Module 3 standard RP-008153 and wide RP-008155):

**Pi Zero 2 W:**
* Board 65 × 30 mm. Mounting holes 3.5 mm from each edge, so 58 × 23 mm spacing.
* Port centres from the SD end: mini-HDMI 12.4, USB-OTG 41.4, USB PWR 54.0.
* CSI connector on the short edge opposite the SD card. The microSD socket is on the component side at the other short edge.

**Camera Module 3, standard and Wide:**
* Identical PCB: 25 × 23.862 × 1.12 mm.
* Identical holes: Ø2.2 at 21 × 12.5 mm spacing, 2.0 mm from the sides and from the connector edge. **This confirms the 21 × 12.5 / Ø2.2 hole pattern in BOM.md.**
* Lens axis centred across the board, 14.4 mm from the connector edge.
* Sensor housing 10.8 mm square.

| | Lens tip in front of PCB | Housing depth | Total depth | Lens ring |
|---|---|---|---|---|
| Standard | 6.98 mm | 3.875 mm | 11.3 mm | Ø5.75 |
| Wide | 8.3 mm | 4.07 mm | 12.0 mm | Ø6.95 |

The connector on the back is 5.71 mm tall.

**Adafruit PiRTC (4282):** 21.3 × 20.0 × 13.6 mm, CR1220 coin cell (Adafruit product page).

**GoPro interface (no official spec exists):** 3.0 mm prongs, 3.1–3.3 mm gaps, Ø5–5.5 hole and Ø15 finger ends agree across several community references. This model uses 3.0 / 3.2 / 5.2 / r7.5.

**Assumed** (please measure a real board and adjust the parameter):

| Item | Value used | Parameter |
|---|---|---|
| Pi PCB thickness | 1.0 mm | `pi_t` |
| microSD socket centre (scaled from the drawing) | 16.8 mm from the connector edge | `pi_sd_y` |
| Card overhang past the PCB edge | 2.5 mm | `pi_sd_protrude` |
| CSI centre (scaled) | 15.2 mm | `pi_csi_y` |
| Micro-USB centre height above PCB | 1.4 mm | `pi_usb_cz` |
| Tallest component on the component face (mini-HDMI) | 3.3 mm | `pi_hdmi_h` |
| Header solder tails on the back | 3 mm | `header_tail` |
| ACT LED position | (53.2, 22.6) | `pi_led` (placeholder only) |
| PiRTC orientation on pins 1–6 | footprint assumed to lie over the Pi from the pin-1 corner | – |
| RTC stack height above the PCB | 17 mm (13.6 mm board + 2.5 mm header plastic + margin) | `rtc_stack_h` |
| Camera lens nose OD (scaled from the drawing) | 7.0 / 8.0 mm | `nose_d`; bore = nose + 1 mm |
| Camera connector depth behind the PCB (derived) | 3.2 mm | `cam_conn_t` |
| FPC plane behind the camera PCB | 1.5 mm | `fpc_off` |
| Wi-Fi antenna location | inferred from the Zero W | see Wi-Fi above |
| Ribbon length | not modelled exactly; the space behind the camera takes the slack | – |

## Open issues / check on first print

1. **Wi-Fi antenna position on the Zero 2 W is not officially documented.** The keep-out zone is inferred from the Zero W. Check your board's silkscreen or copper-free area, then move `ko_*` if needed.
2. **SD access depends on the actual card overhang** (`pi_sd_protrude`) and on `sd_gap`.
   * Too far inside: reduce `sd_gap`.
   * Card fouls the back wall: increase `sd_gap`.
3. **PiRTC footprint orientation is assumed.** If it overhangs toward the back wall, it still clears in height, but check the back-left lid screw block.
4. **Image orientation:** resolved in software. The device code rotates the image 180° by default (see above); a camera used outside this case needs both flips turned off.
5. **GoPro fit varies by brand.** Print one body and test it with your clamp. Tune `prong_t` / `prong_gap`.
6. **Back mount:** the lid's 4 M3 screws carry the load. It is fine for this ~60 g camera, but use the bottom mount for long flex arms or windy sites.
