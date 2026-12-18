# Trellis Cam: case, HQ Camera variant (Raspberry Pi 5 + HQ Camera + varifocal lens)

This is a variant of the main Pi 5 case ([`../README.md`](../README.md)) for the **Raspberry Pi High Quality Camera** (IMX477, CS-mount version) with a **C/CS-mount 2.8–12 mm varifocal lens**. It is meant to hang about 1 m above a seedling tray with the lens pointing straight **down**.

It is a copy of `../trellis_case.scad` with the camera part redesigned. The main design is unchanged. All Pi 5 features are kept: microSD floor slot, power-button pin hole, LED hole, USB-C side cutout, RTC battery ring, rain-shedding vents, passive/active cooling, Wi-Fi keep-out asserts, 3 × M3 lid screws and a supportless two-part PETG print. The changes are listed under *What changed from the main case*.

| File | What |
|---|---|
| `trellis_case_hq.scad` | The parametric model. `part = "body" \| "lid" \| "assembly" \| "section" \| "hood" \| "collar"`. |
| `body.stl` | Chassis: floor, front wall with the HQ camera bosses, fences and gussets, plus the floor openings. Print orientation (front face down). |
| `lid.stl` | Cover with the Pi standoffs, front lip frame, USB-C cutout, vents, RTC ring and **back** GoPro fingers. Print orientation (top down). |
| `hood.stl` | Optional push-on lens hood for the default lens (Ø30.2), flared so it doesn't vignette down to 2.8 mm. Print wide end down. |
| `collar.stl` | Optional split clamp collar (Ø30.2 lens) with an M3 pinch screw. |
| `preview.png` | Assembly cutaway at the lens axis, turned the way it hangs (mount up, lens down), with the default lens and the hood. |
| `preview_section.png` | True 2D section through the lens axis (case horizontal, lens to the right). |

The STLs use the default parameters: passive heatsink, back 2-prong mount, through-bolted camera, heat-set inserts for the Pi and lid, `cs_30x39` lens. Each STL is a single closed solid (checked: one shell, every edge shared by exactly two faces). The variants below compile without errors and give single solids: `cooling="active"`, `mount_pos="bottom"/"quarter20"/"none"`, `cam_fix="insert"`, `tripod_anchor=true`, all lens presets, `pwr_button="flex"`, `lip_t=0`, `mount_prongs=3`, the self-tap options, `usb_a_cutout`, `rtc_battery=false`, and `cable_len` 25–61.

**Outer size:** 43.3 × 74.5 × 93.7 mm (depth × width × height). The main case is 35.6 × 66 × 93.7.
* The back GoPro mount adds 23 mm behind the case (pad 2.5 + bolt 13 + finger end 7.5); in use that is on top.
* The back-focus ring stands 2.0 mm proud of the body's front face (0.6 mm past the lip frame), and the lens hangs below that: 39–64 mm depending on the lens and adapter.
* `cooling = "active"` makes the case 3 mm deeper (46.3 mm).

```
openscad -o body.stl   -D 'part="body"'   trellis_case_hq.scad
openscad -o lid.stl    -D 'part="lid"'    trellis_case_hq.scad
openscad -o hood.stl   -D 'part="hood"'   trellis_case_hq.scad
openscad -o collar.stl -D 'part="collar"' trellis_case_hq.scad
openscad -o preview.png --imgsize=1100,1300 --camera=40,40,-40,75,0,160,400 -D cutaway=true -D in_use_view=true -D show_hood=true trellis_case_hq.scad
openscad -o preview_section.png --imgsize=1400,1100 --viewall --autocenter --projection=ortho --camera=0,0,0,0,0,0,0 -D 'part="section"' trellis_case_hq.scad
```
(`openscad` is `C:/Program Files/OpenSCAD/openscad.exe`. The `echo` lines print the size, lens axis, ribbon slack, centre of mass and camera screw depth.)

---

## How it is laid out

```
     in use (lens DOWN), seen from the USB-C side
                 ┌──╮ GoPro fingers (back wall), bolt at the centre of mass
   ┌─────────────┴──┴───────────┐  ← back wall (UP)
   │ Pi 5 (board horizontal now)│
   │ MIPI ─╮ ribbon, one 90° bend│
   │       ╰─┐                   │
   │  HQ PCB ═════  ← connector + tripod tab toward the case "top"
   │   ║ bosses ║  (10.6 mm, D-cut, fences + gussets)
   └───╨──[ring]─╨────────────────┘  ← front wall (DOWN) + lid lip frame
          │lens│   zoom/focus thumbscrews, all outside the case
          │    │
          ╲____╱   optional flared hood
```

* **Pi 5:** exactly as in the main case: standing on the lid's back wall, microSD/button/LED in the floor, USB-C low on the right-hand side wall (seen from the front).
* **HQ Camera:** the 38 × 38 board sits on 4 bosses on the **inside** of the front wall, 30 × 30 pattern, centred on the lens axis.
  * The bosses are 11.1 mm tall, so the whole aluminium mount stays inside the case. That includes the 1/4"-20 tripod tab (11.5 mm past the PCB edge) and the back-focus lock clamp.
  * Only the knurled back-focus ring (Ø36) comes out, through a Ø37.5 hole in the 4 mm front wall. The lens screws onto it from outside.
  * The bosses are D-cut to clear the Ø36 mount. Two full-height side fences (0.5 mm from the PCB edges, also lateral locators) and two gussets tie the bosses to the floor and the front wall.
* **Load path, lens down:**
  * The lens' weight pulls the HQ PCB *onto* the bosses, so they are in compression and the screws only locate.
  * The front wall is held in front by the lid's **lip frame** (1.2 mm lips over both side edges and the top edge), so the load goes front wall → lid → back mount without loading the M3 screws.
  * Static load is about 2.4–3.3 N with a 53–145 g lens.
* **Mount (default `back`):** in use the back wall faces up. The fingers' bolt sits at the estimated centre of mass (`back_mount_z = -1`), so the case hangs plumb with almost no torque on the GoPro joint. The bolt axis is horizontal, so you can still tilt the camera.
  * Strengthened as in the main case (main README *GoPro mount* and *Mount FEA*): a 2.5 mm doubler pad with 45° chamfered edges, 1.2 mm root fillets on both finger faces, an R2 fillet in each finger's lower root corner (`prong_end_fillet`), and the bolt 13 mm from the pad (`mount_hole_h`, was 9).
  * FEA with the heaviest lens (`c_45x59`, 366 g design mass): hang SF 69, 5 g knock 13.8, twist 3.14, clamp 2.00 (root 2.48), clamp + 5 g 1.98 (root 2.37), all at or above target. **The 3 g side knock reaches only SF 2.43 (target 3)** at the finger-tip lug around the bolt hole, and that assumes a loose thumb screw. The lug size is fixed by GoPro compatibility.
  * **Tightening (HQ): tighten the thumb screw firmly** (more than the main case's finger-tight + ¼ turn; still by hand, no pliers) and re-check it at every inspection: clamp friction then carries the side-knock load instead of the lug. **Or use `mount_pos = "quarter20"`** (below), which has no lug. To use GoPro arms with `quarter20`, fit an **aluminium 1/4"-20-to-GoPro adapter**, not printed fingers.
  * Why not `bottom`: with the lens down, the floor faces sideways. The case would hang about 40 mm off the bolt axis, and only the thumbscrew's friction would stop it from swinging. Use `bottom` only on a rigid arm.
  * `quarter20`: a captive **1/4"-20 nut** in a boss on the back wall instead of fingers. Use it for magic arms, super clamps or ball heads with a standard camera screw. It is the recommended mount for the heavy C-mount lens if the thumb screw can't be kept firmly tight.
* **Cable:** the Pi 5 MIPI connector is top-entry. The ribbon leaves the Pi toward the camera, makes one 90° bend (r = 6.7 mm) and enters the HQ connector from the board edge. This is the first CM3 design's geometry; the CM3 case now bends up into its camera from below (see the warning below).

## Camera orientation and software flip

The HQ board is mounted **connector edge (and tripod tab) toward the case top**, which is rotated 180° from its natural "tripod tab down, cable out the bottom" orientation. The CM3 in the first main-case design was rotated the same way; the redesigned CM3 case (2026-12-17) mounts it upright, connector edge down.

**Software: set `camera.hflip: true` and `camera.vflip: true`** (since 2026-12-17 the main config default is `false`, for the redesigned CM3 case; tap **Turn picture 180°** in the setup wizard).

**⚠ Unverified cable orientation.** This case still uses the first CM3 design's path (one bend *down* into the connector at the top). The CM3 prototype build (2026-12-17) showed that the official same-side cable, seated by the rules, delivers the camera connector edge **down**, so the CM3 case was redesigned. The same is likely here with a same-side cable. Before printing, seat the 38 mm cable on the Pi 5 and the HQ board and check which way the HQ board's connector edge points when it hangs lens forward. If it's down, this case needs the same redesign (camera connector down, cable entering from below).
* rpicam-apps: `--rotation 180`.
* Picamera2: `Transform(hflip=1, vflip=1)`.

Why: the kernel overlays for both sensors declare the same mounting (`rotation = <180>` in `imx477_378.dtsi` and `imx708.dtsi`), so libcamera treats a CM3 and an HQ in their natural orientation identically. Both have the connector at the bottom edge in that orientation. In this case both are flipped, so both need the 180° correction.

With the flips on, looking down the lens:
* **Image top** = the case's lid-top direction (toward the Pi's USB/Ethernet end).
* **Image left** = the USB-C side.

In the downward view all of these directions are horizontal over the tray, so turn the clamp to frame the tray as you like. Check once with a test shot: if the image is upside down, toggle **both** flips together. Never toggle only one; that mirrors the image.

## Cable to buy

* **Buy:** a 22-pin (0.5 mm) → 15-pin (1 mm) camera cable with **same-side contacts**, **38 mm** (the "Pi Zero stub" cable). This is the same part as the main case.
  * The path is 21.4 mm (26.2 mm with `cooling="active"`), which leaves 16.6 mm (11.8 mm) slack.
  * Anything from about 25 to 61 mm fits (`cable_len` is checked).
* **Don't use the cable in the HQ box.** The HQ camera ships with a 200 mm 15→15-pin cable, which does not fit the Pi 5's 22-pin connector.
* **Don't use the official Pi 5 cables** (200/300/500 mm). They are far too long to fold into this case.
* **Contacts:**
  * At the Pi 5: away from the flap.
  * At the HQ: toward the HQ PCB.
  * Main case open issue 1 (the Pi 5 flap side) applies here too.

## Lens

Any C- or CS-mount lens works. The case doesn't constrain the lens size, because the whole lens is outside. `lens_preset` only drives the centre-of-mass estimate (back mount height), the preview, the hood and the collar.

| `lens_preset` | Lens (example) | Mount | Size | Mass | Adapter |
|---|---|---|---|---|---|
| `cs_30x39` (default) | Pimoroni / The Pi Hut "Wide angle 2.8–12 mm lens for the HQ camera" | CS | Ø30.2 × 38.9 | 53 g | **remove** the C-CS adapter |
| `c_33x43` | Arducam LN048-class varifocal | C | Ø33 × 43 | 67.5 g | keep the C-CS adapter (+5 mm) |
| `c_45x59` | Arducam LN049 2.8–12 mm C-mount | C | Ø44.5 × 58.5 | 140 g | keep the C-CS adapter |
| `custom` | `lens_custom_*` | | | | |

The HQ CS version ships with the C-CS adapter ring. C lenses need it; CS lenses go straight onto the back-focus ring.

The HQ is the production camera for heights of about 1–2 m (supported 0.35–2 m overall). For the lens per height (8 / 12 / 16 mm at ~1 / 1.5 / 2 m) and pixels per seedling, see [docs/research/MOUNTING_DISTANCE.md](../../../docs/research/MOUNTING_DISTANCE.md).

**Field of view at 1.0 m** (computed from the sensor: 4056 × 3040 px at 1.55 µm = 6.29 × 4.71 mm, thin-lens, no distortion):

| Focal length | Field at 1 m (W × H) |
|---|---|
| 2.8 mm | 2.25 × 1.68 m |
| 4 mm | 1.57 × 1.18 m |
| 6 mm | 1.05 × 0.79 m |
| 8 mm | 0.79 × 0.59 m |
| 12 mm | 0.52 × 0.39 m |

A standard 1020 tray (about 54 × 28 cm) fills the frame at about 11–12 mm, the long end of the zoom. Raising the camera to about 1.3 m gives more margin at 12 mm.

## Parameters (top of the .scad)

| Parameter | Default | Notes |
|---|---|---|
| `cam_fix` | `through` | `through`: 4 × M2.5 × 16 from the outer front face, head counterbored, nut behind the HQ PCB. The counterbore depth (3.1 mm) is computed so the nut fully engages and the tip stays ≥ 1.1 mm off the heatsink envelope. `insert`: M2.5 inserts in the boss tops, M2.5 × 6 from behind the PCB. |
| `cam_screw_l` | 16 | Through-bolt length; the counterbore follows (asserted 0.5–3.5 mm). |
| `lens_preset`, `lens_custom_*` | `cs_30x39` | See *Lens*. |
| `tripod_anchor`, `anchor_gap` | `false`, 0.5 | Bracket above the HQ tripod tab with a Ø6.6 hole. A 1/4"-20 screw ties the aluminium mount directly to the front wall. See *Assembly*, step 8. |
| `mount_pos` | `back` | `back` / `bottom` / `quarter20` / `none`. |
| `back_mount_z` | −1 | −1 = estimated centre of mass. It uses the assumed masses in the `.scad`. |
| `mount_pad` | 2.5 | Doubler pad under the back fingers or nut boss, 45° chamfered edges. |
| `mount_hole_h` | 13 | Bolt axis distance from the pad surface (was 9; FEA). |
| `prong_fillet`, `prong_end_fillet` | 1.2, 2 | Root fillets on both finger faces, and in each back finger's lower root corner. |
| `prong_gusset`, `ef_chamfer` | 3, 0.4 | Bottom mount only: gusset behind the fingers and elephant-foot chamfer. |
| `hood_len`, `hood_f`, `hood_grip`, `hood_t` | 12, 2.8, 8, 1.6 | Flare half-angle = atan(3.95 / `hood_f`) + 5°. The default never vignettes at 2.8 mm but is a wide, shallow cup. If you only use ≥ 6 mm, set `hood_f = 6` for a tighter, more effective hood. |
| `collar_w`, `collar_clear` | 10, 0 | Collar ID = lens OD + `collar_clear`. |
| `cooling`, `cool_clear_passive`, `cool_clear_active` | `passive`, 1.0, 3.0 | With `active`, the HQ board covers about a third of the fan intake, so there is 3 mm of air between the cooler and the connector. |
| `front_t`, `lip_t`, `lip_w` | 4, 1.2, 2 | `lip_t = 0` removes the lip frame. Not recommended for lens-down use. |
| `mipi_port` | `eth` | `hdmi` is rejected: the lower connector would put the 38 mm board into the floor. |
| All Pi / access / shell parameters | as main | `pi_fix`, `lid_fix`, `pwr_button`, `led_window`, `usb_a_cutout`, `rtc_battery`, `vents`, `tol`, … |
| `in_use_view`, `show_lens`, `show_hood`, `cutaway`, `xray`, `explode` | | Assembly view only. |

The `assert()`s stop the render when:
* a fastener lands in the Wi-Fi keep-out
* the ribbon bend is too tight, or `cable_len` doesn't fit
* the tripod tab hits the lid rib or the port stack
* the lock clamp hits the floor
* the side screw has no room
* the RTC battery hits the board or a fence
* a camera screw tip reaches the heatsink
* an insert is deeper than its boss, or the back block blocks the USB-C plug

## What changed from the main case (and why)

1. **Camera mount:** 4 tall D-cut bosses (M2.5, 30 × 30) plus fences and gussets replace the CM3's short M2 bosses. The front wall is 4 mm thick (was 3), with a Ø37.5 hole and a 1 mm outer chamfer instead of the window pocket. There is no window: the lens is outside.
2. **Lid front lip frame** (new): it carries the lens load from the front wall into the lid.
3. **Case 8.5 mm wider** on the USB-C side.
   * Why: the HQ board, centred on the MIPI connector, overhangs the Pi's USB-C edge by 10.65 mm, plus the fence.
   * USB-C consequence: the socket face is now **14.1 mm** inside the outer wall (main case: about 6.7 mm). The plug overmold must be at least 14 mm long and fit 13 × 8 mm. The official 27 W PSU (19 mm, 12 × 7) fits. Short-boot cables may not reach.
   * RTC consequence: the RTC battery ring stays on the USB-side wall, now about 14 mm from the J5 connector instead of 8 (see open issue 6).
4. **Lid screw 2 of 3 moved:** the front USB-side floor screw became a **horizontal M3 × 8 through the USB-side wall** into an insert in a boss at the foot of the body's USB-side fence.
   * Why: its floor block collided with the HQ board's lower corner and boss.
   * Unchanged: the front GPIO-side and back USB-side screws still go in from under the floor.
   * Still 3 inserts, 3 × M3 × 8.
5. **Back mount is the default** (now also in the main case), at the centre of mass, with the same strengthened pad and fingers as the main case. The `quarter20` nut option is ported to the main case too.
6. **`active` cooling** keeps 3 mm (not 1 mm) between the cooler and the HQ connector, so the case is 3 mm deeper. The camera also sits 3 mm lower, and the side screw drops automatically.
7. `mipi_port = "hdmi"` is no longer possible.

## Printing

* **Material:** PETG. 0.2 mm layers, 3–4 perimeters, 25–30 % infill. Use **4 perimeters + 40 % infill for the body**: it carries the lens.
* **Supports:** none.
* **Body:** prints front face down. Use a 3–5 mm brim: it stands 91.5 mm tall.
  * The bosses, fences and gussets grow straight up.
  * The side-screw insert hole is a teardrop.
  * The ring hole and the camera screw counterbores are on the bed side.
* **Lid:** prints top down.
  * The Pi standoffs, the side-screw hole and the nut boss are teardrops.
  * The lips are vertical strips; the screw blocks and the fingers' doubler pad have 45° tops.
* **Hood:** prints wide end down (the cone leans inward, so it is self-supporting).
* **Collar:** prints flat.
* **Fit check:** the lid drops over the body. The front wall's top edge slips between the rib and the top lip, and its side edges sit behind the side lips. If it is tight, raise `tol` to 0.3–0.35.

## Hardware list (for reconciling with [`../../BOM.md`](../../BOM.md) and [`../../ORDERING.md`](../../ORDERING.md))

**Fastener standard:** every case joint (lid, body, printed accessories) uses **M3** (ruthex M3 × 5.7 inserts, Ø4.0 × 6.7 holes; A2 screws). Smaller sizes appear only where a board's own mounting holes dictate them: Camera Module 3 Ø2.2 → M2, Pi 5 Ø2.7 → M2.5, HQ Camera Ø2.5 → M2.5. Never drill board holes out (the pads are the ground ring). The GoPro mount stays **M5**, the GoPro-accessory standard. New parameters and parts must follow this.


| Qty | Part | Where | Hole in print |
|---|---|---|---|
| 1 | **Raspberry Pi High Quality Camera, CS-mount version** (ships with the C-CS adapter ring and a 200 mm 15→15 cable that is **not** used) | front wall bosses | Ø37.5 ring hole |
| 1 | **Varifocal lens 2.8–12 mm, CS-mount** (e.g. Pimoroni / The Pi Hut wide-angle 2.8–12 mm for HQ, Ø30.2 × 38.9, 53 g), **or** a C-mount varifocal (Arducam LN049 Ø44.5 × 58.5, 140 g) used **with** the C-CS adapter | on the HQ back-focus ring | – |
| 4 | **M2.5 × 16** pan/cheese-head machine screw (ISO 7045/1207, A2 stainless) | front face → bosses → HQ PCB corner holes | Ø2.9 through, Ø5.8 × 3.1 counterbore |
| 4 | **M2.5 hex nut** (ISO 4032 / DIN 934, 2.0 mm, A2) + a drop of medium threadlocker | behind the HQ PCB | – |
| 4 | **ruthex M2.5 × 5.7** heat-set insert (RX-M2.5x5.7) | Pi standoffs (lid back wall) | Ø4.0 × 6.7 deep |
| 4 | **M2.5 × 6** pan-head machine screw (A2) | Pi PCB → standoffs | – |
| 3 | **ruthex M3 × 5.7** heat-set insert (RX-M3x5.7) | 2 lid blocks (front GPIO-side, back USB-side) + 1 horizontal in the body's side-screw boss | Ø4.0 × 6.7 deep |
| 3 | **M3 × 8** button-head screw (ISO 7380, A2) | 2 from under the floor, 1 through the USB-side wall | Ø3.4 clearance |
| 1 | **M5 GoPro thumb screw** (M5 × ~20–25), or M5 × 25 DIN 912 + M5 nyloc nut | back GoPro fingers ↔ clamp/arm | Ø5.2 |
| 1 | Camera cable, 22-pin (0.5 mm) → 15-pin (1 mm), **same-side contacts**, **38 mm** ("Pi Zero stub camera cable"); 25–61 mm fits | Pi 5 CAM/DISP (Ethernet side) → HQ connector | – |
| 1 | Cooling, one of: passive heatsink ≤ 10 mm tall, **or** the official Active Cooler (`cooling = "active"`) | on the Pi | – |
| 1 | *(optional)* Raspberry Pi RTC Battery (ML-2020, JST-SH) | ring on the USB-C side wall | ring ID Ø20.8 |
| 1 | Power: Raspberry Pi 27 W USB-C PSU (overmold 12 × 7 × 19 mm). Other plugs need an overmold ≤ 13 × 8 mm **and ≥ 14 mm long** | USB-C cutout | 13.5 × 8.5 |
| 1 | *(option `mount_pos = "quarter20"`)* **1/4"-20 UNC hex nut** (7/16" AF × 7/32"), replaces the GoPro fingers; arm screw ≤ 15 mm thread | nut pocket in the back boss, inserted from inside | hex 11.4 AF, Ø6.6 bolt hole |
| 1 | *(option `tripod_anchor = true`)* **1/4"-20 × 3/8"** (9.5 mm) socket or button-head screw + 1/4" (M6) washers or shims to fill the 0.5 mm gap | bracket → HQ tripod thread | Ø6.6 |
| 1 | *(optional)* `hood.stl` (printed) | push-on over the lens front | grip ID = lens OD + 0.4 |
| 1 | *(optional)* `collar.stl` (printed) + **M3 × 16** screw + **M3 nut** | split clamp on the lens | Ø3.4, M3 nut trap |
| – | *(recommended)* paint pen / nail varnish for witness marks; Kapton or gaffer tape | zoom/focus rings | |

* **Changes from the main case list:**
  * The camera screws are 4 × M2.5 × 16 + 4 nuts (main: 4 M2 inserts + 4 × M2 × 5). With `cam_fix = "insert"`, use 4 × ruthex M2.5 × 5.7 (Ø4.0 × 6.7) + 4 × M2.5 × 6 from behind the PCB, and no nuts.
  * There is no window disc.
  * One M3 screw now goes in sideways (same insert and screw type).
  * The camera is the HQ + lens.
  * The cable is unchanged (38 mm, 22→15, same-side).
* **HQ mounting holes are Ø2.5** (drawing). M2.5 screws are a snug fit; run the screw through once to clear the plating, or use M2 × 16 + M2 nuts if it won't pass. Don't drill the holes out: the pads are the ground ring.

## Assembly

1. **Inserts:** with an iron at about 230 °C (PETG):
   * 4 into the Pi standoffs and 2 into the lid's M3 blocks, as in the main case.
   * 1 **horizontally** into the side-screw boss on the body's USB-side fence foot (the hole opens on the body's USB side).
   * If `cam_fix = "insert"`, also 4 into the camera boss tops.
2. **Prepare the HQ camera:**
   * For a **CS** lens, unscrew and keep the C-CS adapter ring. For a **C** lens, leave it on.
   * Check that the back-focus ring is screwed fully in and its lock screw is snug. That is the position the drawing (and this case) assumes.
   * Connect the 15-pin end of the 38 mm cable to the HQ: contacts toward the HQ PCB, latch closed.
3. **Camera into the body:** stand the body on its floor. From inside, place the HQ board on the 4 bosses with the **connector edge (and tripod tab) up, toward the top of the front wall**, so the back-focus ring passes through the round hole.
   * Push the 4 × M2.5 × 16 through from the outer front face.
   * Hold each M2.5 nut behind the PCB (tweezers) and tighten **gently**: snug, then 1/8 turn. The PCB sits flat on the bosses.
   * Add a drop of medium threadlocker on the nuts.
4. **Cooling, ribbon, Pi, RTC battery:** as in the main case (steps 3–6 there). Ribbon to the **Ethernet-side** CAM/DISP connector, contacts away from the flap.
5. **Close:** lower the lid over the body.
   * The ribbon falls into one 90° bend in front of the heatsink.
   * The front wall's top edge must slip between the rib and the top lip, and its side edges behind the side lips.
   * Fasten 2 × M3 × 8 from under the floor and 1 × M3 × 8 through the USB-side wall (low, near the front).
6. **Lens:** screw the lens onto the back-focus ring (CS directly; C onto the adapter) until it seats. Hold the lens by its rear barrel, not by the zoom/focus rings.
7. **Mount:** fit the GoPro thumbscrew and hang the case from the clamp/arm with the lens down. The back wall faces up, and the case should hang plumb. **Tighten the thumb screw firmly** by hand (see *Mount* above) and re-check it monthly, or use the `quarter20` mount.
8. *(Option `tripod_anchor`)*
   * Before step 5, put a washer or shim stack into the gap between the bracket and the tripod tab end. It should fill the gap without lifting the tab (nominal 0.5 mm; the tab length is scaled, so measure).
   * Then drive a 1/4"-20 × 3/8" down through the bracket into the tripod thread, snug only. Over-tightening bends the HQ PCB.
9. **microSD, power, button:** as in the main case. The USB-C plug enters the side wall 14 mm deep; lead the cable downward for a drip loop.

## Setting zoom and focus (once per experiment), and locking them

Varifocal CCTV lenses have two rings, **zoom** (marked W–T) and **focus** (N–∞). Each has a **thumbscrew that is also its lock**. Zoom shifts focus on these lenses, so always zoom first and then focus.

1. Hang the camera at its final height over the tray, with grow lights on as during the experiment. Lay something flat and detailed at tray level: a newspaper page or a printed focus chart.
2. Start a live preview:
   * On the Pi: `rpicam-hello -t 0 --info-text "focus %focus"`. The title bar shows a focus figure of merit; higher is sharper.
   * Or use the Trellis web preview (MJPEG).
3. **Zoom:** loosen the zoom thumbscrew about ½ turn and rotate the ring by its thumbscrew until the tray fills the frame (about 11–12 mm for a 1020 tray at 1 m). Tighten finger-tight.
4. **Focus:** loosen the focus thumbscrew, rotate until `%focus` peaks (sweep past the peak and come back), and tighten finger-tight. Re-check the zoom framing; repeat 3–4 once if needed.
5. **Back focus**, only if the lens can't focus at your zoom setting (the focus ring hits its end stop):
   * Lid off: loosen the HQ's back-focus lock screw (the small clamp screw on the split lug of the HQ mount; in this case the lug is at the floor-side edge of the camera, and a hex key reaches it from the side).
   * Turn the knurled ring a little, re-lock, and repeat 3–4.
   * A CS lens with the C-CS adapter still fitted, or a C lens without it, will not focus at all. Check the adapter first.
6. **Lock:**
   * Tighten both thumbscrews firmly by hand (no pliers: the brass threads strip).
   * Draw a **witness mark** across each ring and the barrel with a paint pen, so you can see at a glance if anything moved.
   * For long experiments or vibration (fans), wrap a turn of Kapton or gaffer tape over each ring/barrel joint.
   * Optionally print `collar.stl` and clamp it across a ring/barrel joint with an M3 × 16 and nut. This only works where the ring and the barrel have the same OD; otherwise use tape.
   * Write the focal length / ring marks in the experiment notes.
7. **Hood (optional):** push `hood.stl` onto the lens front after focusing. It sits on the front rim, clear of the thumbscrews (8 mm grip). Check the preview corners for vignetting, especially at the 2.8 mm end.

## Dimensions: verified vs assumed

**HQ Camera, verified from the official CS-mount mechanical drawing** (RP-008200-DS-1, also on p. 4 of product brief RP-008202-DS):

| Item | Value | Parameter |
|---|---|---|
| PCB | 38 × 38 mm, 1.4 mm thick | `hq_w`, `hq_t` |
| Mounting holes | Ø2.5, 4 mm from the edges → 30 × 30 pattern, centred on the lens axis | `hq_hole`, `hq_hole_d` |
| Back-focus ring | Ø36 knurled, 5.8 mm wide; ring front → PCB back 18.58 mm (ring fully in) | `hq_ring_d`, `hq_ring_u` |
| Mount bore / thread | Ø22.4 bore, Ø30.75 | (not modelled) |
| Mount tab front faces → PCB back | 12.04 mm (10.35 to the PCB front is also labelled; the model uses the larger 10.64) | `hq_tab_f` |
| Tripod block | 7.62 deep, 13.97 wide at the end, on the **same edge as the FPC connector** | `hq_tripod_u`, `hq_tripod_end` |
| Back-focus lock clamp | 10.16 wide, 5.02 deep, 0.8 slot, opposite edge | `hq_lock_*` |
| FPC connector | 15-pin, on the back side at the tripod edge; 5.71 tall × 2.75 deep | `hq_conn_h`, `hq_conn_t` |

**HQ Camera, from the product brief (RP-008202-DS):**
* Tripod mount: 1/4"-20 ("integrated tripod mount").
* Back focus: 12.5–22.4 mm (CS variant).
* Sensor: 7.9 mm diagonal; 1.55 µm pixels, 12.3 MP. With 4056 × 3040 px this gives a 6.29 × 4.71 mm active area (computed).
* Ships with a C-CS adapter and a 200 mm ribbon.

**Other sources:**
* **Orientation:** `rotation = <180>` in both `imx477_378.dtsi` and `imx708.dtsi` (raspberrypi/linux, rpi-6.6.y), so the HQ and CM3 are treated alike by libcamera.
* **C vs CS flange distance:** 17.526 vs 12.526 mm, so the adapter is 5 mm (standard).
* **Lens sizes:**
  * Pimoroni listing: CS 2.8–12 mm, 30.2 × 38.9 mm, 53 g.
  * Arducam LN049 (2.8–12 mm C): Φ44.5 × 58.5 mm, 140 g.
  * LN048-class: Φ33 × 43 mm, 67.5 g (Fabtolab listing).
  * The retailer listings disagree with each other (see open issues).
* **Pi 5 data:** everything not listed below is as in the main README.

**Assumed** (measure a real part and adjust):

| Item | Value used | Parameter |
|---|---|---|
| Tripod tab length past the PCB edge; flare 24 mm wide at the edge (scaled) | 11.5 mm | `hq_tripod_len`, `tripod_2d` |
| Lock clamp past the opposite edge (scaled) | 2.7 mm | `hq_lock_len` |
| Mount body behind the ring fits inside Ø36 | Ø36 | `hq_body_d` (bosses D-cut at r 18.75) |
| Back-focus lock screw head position (sideways on the clamp) | – | hex-key relief in `cam_clear()` |
| HQ connector width; FPC plane behind the PCB; other back-side parts | 21; 1.5; ≤ 1.5 mm | `hq_conn_w`, `hq_fpc_off`, `hq_back_h` |
| No HQ components within ~2.5 mm of the corner holes on the back (nut seats) | – | – |
| Tripod thread depth (for `tripod_anchor` screw length) | ≥ 6 mm | – |
| Masses for the centre of mass: HQ 30 g, Pi + heatsink 58 g (+25 g with the Active Cooler instead), case 100 g; lens per preset (+5 g for the adapter) | CoM y 40.4 / z 40.8 mm | `hq_mass`, `pi_mass`, `case_mass` |
| Lens thumbscrew protrusion (preview only) | 9 mm | `ts_len` |
| Same-side cable works for HQ (connector on the back, contacts toward the PCB, like the CM3) | – | – |

## Open issues / check on first print

1. **HQ mount envelope behind the ring.** Only the ring (Ø36) and the tabs are on the drawing. If the aluminium body between the PCB and the ring is wider than Ø36 anywhere, it will touch the D-cut bosses: trim the bosses, or raise `ring_clear` in the `.scad`.
2. **Tripod tab length and flare** were scaled from the drawing. They matter only for the clearance cut (0.5 mm all round) and for `tripod_anchor` (gap 0.5 mm, shim it). Measure before using the anchor.
3. **Lens sizes vary a lot between "2.8–12 mm" products.** Retailer listings disagree (e.g. one Arducam page is Ø44.5 × 58.5 / 140 g, others list 4–12 mm models under the same title).
   * The case accepts any lens.
   * Re-export `hood.stl`/`collar.stl` with the right `lens_preset` or `lens_custom_d`.
   * Set the matching mass so the back mount lands at the centre of mass (a few mm off doesn't matter).
4. **Image circle.** Many cheap CCTV 2.8–12 mm lenses are 1/3" format (about 6 mm image circle). On the HQ's 7.9 mm sensor diagonal they vignette the corners at the wide end. Buy a lens sold for the HQ camera (1/2.3" or larger), or crop in software.
5. **USB-C reach 14.1 mm.** Use the official 27 W PSU or another plug with an overmold of at least 14 mm. A short-boot plug won't seat.
6. **RTC battery lead** must now reach about 14 mm from J5 to the ring (main case: about 8). The lead length isn't published. If it's short, stick the battery on the floor-side of the battery area or leave `rtc_battery = false`.
7. **Active Cooler + HQ:** the 38 mm board shades about a third of the fan intake at 3 mm. Measure with `vcgencmd measure_temp` / `get_throttled` during a long preview. The side vents at fan height are kept.
8. **Main case issues still apply:** Pi 5 FPC contact side (issue 1), 38 mm stub on a Pi 5 (issue 2), microSD access (3), thermals (4), GoPro fit (10).
9. **HQ hole size:** Ø2.5 holes vs M2.5 screws (snug); fall back to M2 if needed.
10. **Side M3 screw** is a new, horizontal insert in the body. Press the insert in squarely (it is printed as a teardrop) and don't overtighten.
11. **Back-focus lock screw** is only reachable with the lid off. Set the back focus before final closing if your lens needs it.
12. **Stray light:** the gap round the back-focus ring (0.75 mm) lets light into the case, not into the lens: the lens/mount path is light-tight. Grow-light glare on the front element is what the hood addresses.

## Sources

* Raspberry Pi HQ Camera, CS-mount mechanical drawing RP-008200-DS-1: <https://pip-assets.raspberrypi.com/categories/659-raspberry-pi-high-quality-camera/documents/RP-008200-DS-1-hq-camera-cs-mechanical-drawing.pdf> (via <https://datasheets.raspberrypi.com/hq-camera/hq-camera-mechanical-drawing.pdf>)
* Raspberry Pi HQ Camera product brief RP-008202-DS (CS + M12): <https://pip-assets.raspberrypi.com/categories/659-raspberry-pi-high-quality-camera/documents/RP-008202-DS-1-hq-camera-product-brief.pdf>
* Raspberry Pi HQ Camera product page: <https://www.raspberrypi.com/products/raspberry-pi-high-quality-camera/>
* Sensor overlays: <https://github.com/raspberrypi/linux/blob/rpi-6.6.y/arch/arm/boot/dts/overlays/imx477_378.dtsi>, <https://github.com/raspberrypi/linux/blob/rpi-6.6.y/arch/arm/boot/dts/overlays/imx708.dtsi>
* Lenses:
  * <https://shop.pimoroni.com/products/wide-angle-2-8-12mm-lens-for-the-raspberry-pi-high-quality-camera>
  * <https://www.arducam.com/product/arducam-2-8-12mm-varifocal-c-mount-lens-for-raspberry-pi-hq-camera-with-c-cs-adapter/>
  * <https://welectron.com/Arducam-LN049-28-12mm-Varifocal-C-Mount-Lens-for-Raspberry-Pi-HQ-Camera>
  * <https://www.fabtolab.com/arducam-varifocal-m-mount-lens-c-cs-adapter>
  * <https://thepihut.com/collections/raspberry-pi-store/products/c-mount-lens-for-raspberry-pi-hq-camera-2-8-12mm-varifocal>
* Everything Pi 5, cable, cooling, RTC and GoPro: see [`../README.md`](../README.md#sources).
