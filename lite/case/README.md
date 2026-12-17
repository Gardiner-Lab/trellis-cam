# Trellis-CAM Lite: case (ESP32-CAM + ESP32-CAM-MB)

This is the parametric, 3D-printable case for the **Trellis-CAM Lite**: an AI-Thinker-style **ESP32-CAM** (OV2640 camera, microSD slot) plugged onto an **ESP32-CAM-MB** micro-USB shield and powered from USB 5 V all the time. It hangs 0.3–1 m above a seedling tray in a growth chamber (20–30 °C, high humidity, possible misting, under LED grow lights), with the lens looking straight down.

The Lite is an equal build option alongside the Raspberry Pi 5 Trellis Cam ([`hardware/case/`](../../hardware/case/README.md)). It belongs to the same case family, so labs can mix both cameras on the same mounts:

* **Mount:** the same GoPro-style fingers: 2 fingers, 3.0 mm thick, 3.2 mm gap, R7.5 ends, Ø5.2 hole for an M5 thumb screw, 13 mm bolt height, the same root fillets.
* **Fasteners:** the same standard. Every case joint uses ruthex M3 × 5.7 heat-set inserts (Ø4.0 × 6.7 mm holes) and A2 stainless screws. Nothing is screwed through the ESP32-CAM: it has no mounting holes, so a cradle of posts, walls and ledges holds the boards.
* **Style and printing:** the same bio style, made from the same leaf data, and the same PETG print profile.

**Three printed pieces, every joint screwed (revision 2).** A print test of the first version showed that its push-in parts depend too much on the printer: the snap-in hood did not fit, the microSD door plug was loose and the flash-LED plug did not fit. This version has **no snap, press or friction fit and no small loose part**:

| Problem in revision 1 | Fix in revision 2 |
|---|---|
| Push-in calyx hood (+ window disc clamped by it) didn't fit | The hood is **sunk into the cap**: the lens sits at the top of a field-of-view cone, 7.5 mm above the flat cap face (the same depth the separate hood gave). No hood part, no window disc. |
| microSD door plug too loose | **No door.** The slot in the SD-end wall stays open, with a 45° flare for a fingernail / pen tip and a drip brow over it. The card swaps without opening the case. |
| Flash-LED plug didn't fit | **No hole, no plug.** The cap is solid under the LED, and a closed baffle box round it keeps any light inside. |
| Cap hooked in at the USB end (a tolerance-dependent tongue) | The cap sits on **4 × M3** into four corner inserts (A1–A4). |
| The ESP32-CAM's own RST button (between the boards) couldn't be reached, and most boards need it pressed after every plug-in | A labelled **RST hole**: an angled paper-clip channel in the vent wall runs down under the MB onto it (*RST hole*). |

Clearances: boards → walls 0.5 mm per side, cap lip → walls 0.4, camera holder → clip 0.35, stem sockets → bosses 0.4, M3 clearance holes Ø3.6.

![Assembly](preview.png)

**Printable assembly guide (A4 PDF, inserts, steps, focus, flashing):** [`assembly_guide/Trellis_CAM_Lite_Assembly_Guide.pdf`](assembly_guide/Trellis_CAM_Lite_Assembly_Guide.pdf)

| File | What |
|---|---|
| `trellis_lite_case.scad` | The parametric model. `part = "assembly" \| "exploded" \| "section" \| "body" \| "cap" \| "stem"`. Every board dimension and clearance is a parameter at the top. |
| `test_coupon_lite.scad` / `.stl` | Fit-test coupon (about 1 h 30 min and 12.4 g, no brim). Print it first (see *Fit test first*). |
| `lite_body.stl` | Body: an upturned cup with the top and four walls. It holds the board stack and carries the USB opening, the open microSD slot, the IO0/MB-RST pin holes, the angled channel to the ESP32-CAM's own RST button, the cable clip, the leaf vents, the logo, the four corner shoulders for the cap inserts and the two stem bosses. Prints upright. |
| `lite_cap.stl` | Cap, the lens face, with the anti-glare hood sunk into it. It carries the hood cone and lens bore, the camera seat and square clip, the board posts, the closed flash-LED baffle and the leaflet vents/drains. Prints face down. |
| `lite_stem.stl` | Leaf-shaped saddle with the GoPro fingers. Prints standing on its petiole collar (no brim). |
| `preview.png`, `preview_section.png`, `preview_exploded.png` | Assembly views, the section at the lens axis, and the exploded view (placeholder boards in colour). |

```
openscad -o lite_body.stl  -D 'part="body"'  trellis_lite_case.scad
openscad -o lite_cap.stl   -D 'part="cap"'   trellis_lite_case.scad
openscad -o lite_stem.stl  -D 'part="stem"'  trellis_lite_case.scad
openscad -o test_coupon_lite.stl test_coupon_lite.scad      # cuts its body pieces from lite_body.stl: export that first
openscad -o preview_section.png --imgsize=1400,1300 --viewall --autocenter --projection=ortho --camera=0,0,0,0,0,0,0 -D 'part="section"' -D 'body_stl="lite_body.stl"' trellis_lite_case.scad
openscad -o preview_exploded.png --imgsize=1300,1700 --camera=20,13,5,62,0,215,300 -D 'part="exploded"' -D explode=14 -D 'body_stl="lite_body.stl"' trellis_lite_case.scad
openscad -o preview.png --imgsize=1400,1100 --camera=22,13,12,68,0,335,190 -D 'body_stl="lite_body.stl"' trellis_lite_case.scad
```

(`openscad` is `C:/Program Files/OpenSCAD/openscad.exe`; version 2021.01 was used. The body takes 10–20 min to render (CGAL and the vein cutters). For previews, `body_stl="lite_body.stl"` imports the exported body instead. The other parts take seconds to a few minutes.)

**Outer size:**
* **Case:** 58.7 × 39.2 × 33.3 mm (length × width at the corner shoulders × height), without the cable clip. The lens face is flat: the hood is inside the cap. (Revision 1 was 28.8 mm tall plus a 4.5 mm hood below, so the overall height is the same.)
* **Stem:** adds 28.8 mm above, up to the finger tips. The M5 bolt sits 21.3 mm above the case top.
* **Mass:** about 40 g of PETG, plus about 16 g for the boards.

---

## How it is laid out

```
   side view (section at the lens axis, IO0 side removed)
                       ┌─ stem: leaf saddle + 2 GoPro fingers (M5)
            ═══════════╧═══════════  2 x M3 into top bosses (inserts B)
   ┌──────────────────────────────────────────┐ top (2.2)
   │  ▁▁ MB stop ledges / cross rib ▁▁         │
   │ ══════ ESP32-CAM-MB (components down) ════╪═ micro-USB ⊂═ plug → drip loop
   │   ▌female headers 8.5▐        [IO0/RST]   │                  └ cable clip
   │ ══════ ESP32-CAM (camera side down) ══════│ ← PCB antenna (this end)
 ▔▔│  ▐SD socket▌  FPC conn.   flash LED        │
SD ⊏ card (open slot, brow above)  ▐baffle▐   ▐post
   │  post ▐OV2640▌clip                         │
   │      ▕ lens boss ▏                          │
   └──────╲  hood  ╱─────────leaflet vents──────┘ cap (2.0) = flat lens face
  (A1,A2)  ╲cone ╱                        (A3,A4)  4 x M3 into the corner shoulders
```

* **The stack lies flat.** The OV2640 lens points out of the camera side of the ESP32-CAM, at 90° to the board. To look down, the stack lies flat with the ESP32-CAM at the bottom (camera side down) and the MB shield on top of it (its components face down, onto the CAM's pins).
* **Board heights:** the board posts in the cap hold the ESP32-CAM board 15.55 mm above the cap's outer face. Gravity keeps the stack on the posts when the camera hangs. Ledges and a cross rib under the top stop the MB 0.5 mm above its nominal position, so nothing rattles when the case is turned over.
* **Camera mount:** the OV2640 module sits flat on the cap's lens boss, inside a square clip (holder + 2 × 0.35 mm, 2 mm tall, with a lead-in), so it can't tilt. The clip is a drop-in, not a press fit: up to 0.35 mm of side play shifts the view by 0.35 mm at the plants and doesn't touch the focus. The posts press the module 0.2 mm into its foam tape, so it stays seated. The 2.4 mm lens barrel sits in a Ø8.1 bore.
* **Sunk hood (no window):** the lens tip is 7.5 mm above the flat cap face, at the top of a cone that is the lens's field of view +5° (`lens_fov = 78°` diagonal, which covers the standard 66–78° OV2640 lenses). It narrows from Ø17.5 at the face to the Ø8.1 lens bore, 4.9 mm up. The cone is 44° from vertical, so it prints face down without support or bridges. It shades the lens from side light like the old hood did. There is **no window disc**: a downward-facing lens 7.5 mm up a cone can't catch drips, the case is vented to the room anyway (a window never sealed it), and a flat window reflected the grow lights and fogged in humid air. It was also the only part that needed clamping. Wipe the lens with a lens tissue if it gets dusty.
* **Water and heat:**
  * **Intake:** cool air enters through the leaflet slots in the cap. They face down, so drips can't fall in, and any condensation drains out of them.
  * **Exhaust:** warm air leaves through the leaf-vein vents on the IO0-side wall. Every vent is a 45° channel with its inner end higher, so there is no straight line of sight, and drips run outward. The open area is 98 mm² in the cap and 149 mm² in the side wall (the vents stop short of the CAM RST channel), for an ESP32 that dissipates about 0.5–1 W.
  * **Clearance:** the electronics sit ≥ 11 mm above the cap plate. Only the plastic camera holder touches the cap.
* **Antenna:** the ESP32-S module's PCB antenna is at the USB end of the ESP32-CAM. The USB-end cap inserts A3, A4 sit in the corner shoulders outside the cavity, low down at the cap: no added metal comes within **9.9 mm** of the antenna zone (an `assert()` checks ≥ 5 mm), and none is level with the board or above it. The only metal nearer is the MB's own micro-USB receptacle and plug, which the boards dictate. The plastic over it is 2.2 mm (the top, plus 13 mm of air) and 2.4 mm (the walls). At 2.4 GHz that detunes the antenna only negligibly.

## Board dimensions: verified vs assumed

Sources:
* **[D]** the AI-Thinker ESP32-CAM product-size drawing, in the ESP32-CAM-MB product PDF.
* **[S]** seller data from the Tinytronics product pages: ESP32-CAM (SKU 002132) "40x27x12mm (including headers, without camera)"; ESP32-CAM-MB (SKU 004470) 40 × 27 mm, 6 g, 2.54 mm pitch, CH340C, and "The RST button on this shield does not work". No other dimensions are published there.
* **[P]** scaled from top-view photos (Random Nerd Tutorials pinout, AI-Thinker/Tinytronics photos).
* **[A]** assumed. **Measure these.**

| Item | Value | Source |
|---|---|---|
| ESP32-CAM PCB | 27.0 × 40.5 mm (drawing and seller: 27 × 40; 40.5 leaves room for the datasheet's upper value) | [D] [S] |
| ESP32-CAM thickness incl. headers, no camera | 12 mm = front pin tails 2.5 + PCB 1.0 + spacer 2.5 + male pins 6.0. The SCAD asserts that this stays within ±0.5 mm of 12. | [S] (split [A]) |
| Header rows | 2 × 8 pins, 2.54 mm pitch, 2.07 mm in from the long edges (22.86 mm apart); first pin 4.35 mm from the SD end | [D] |
| PCB antenna zone | 6.3 mm at the end **opposite** the headers (the USB end) | [D] |
| microSD socket | On the **camera side**, at the **header end**. The card mouth is on that short edge, under the camera module. | [P], photos |
| Lens axis | 10.4 mm from the SD-end edge, centred (13.5 mm) across | [P] |
| Flash LED (white, GPIO4) | Camera side, 31.8 mm from the SD end, 24.8 mm across; next to the FPC connector at the antenna end | [P] |
| Red status LED (GPIO33) and the CAM's RST button | **Back side**, between the two boards when stacked. The RST button is a top-push switch facing the MB, **right by the 5V pin** (the last pin of the 5V/GND row, at the USB end of the row). `cam_rst_pos` = 22.1 / 5.8 mm puts it just inboard of that pin. An angled channel reaches it (see *Reset*). | position: user, on the real board; exact centre [A] |
| MB: micro-USB | At the **antenna end** short edge | photos |
| MB: IO0 / RST | Side-push buttons on the two long edges, ~7 mm from the USB end, sticking out ~1 mm (IO0 on the 5V/GND side). **MB RST does nothing** on Tinytronics units. | [P], [S] |
| ESP32-CAM-MB PCB | 40 × 27 mm, sticks out past the CAM at the USB end | [S]; [A] offset `mb_x0 = 2.8` |
| PCB thickness CAM / MB | 1.0 / 1.6 mm | [A] |
| Male header spacer / female header height | 2.5 / 8.5 mm (CAM back → MB face 11.0 mm). The 6 mm male pins seat 2.5 mm short of the female header's bottom. | [A]; the CAM part matches the 12 mm [S] figure |
| SD socket height | 1.85 mm | [A] |
| OV2640 module | Holder 8.5 × 8.5 × 3.6 mm, module height 6.0 mm, barrel/focus ring Ø7.5, foam tape 0.4 mm | [A] |

> Correction to the brief: the microSD card is not at the end opposite the camera. It enters at the **header end, under the camera module**, and the antenna is at the other end. The case is laid out to the drawing and photos.

### Please measure these (calipers), then set the parameters

1. **Stack height:** from the ESP32-CAM's camera-side face (PCB surface, not the SD socket) to the MB's back face (PCB, not the solder tails), with the boards fully plugged together. The model assumes `cam_t + male_spacer + hdr_h + mb_t` = 1.0 + 2.5 + 8.5 + 1.6 = **13.6 mm**. Tinytronics' 12 mm figure covers the ESP32-CAM alone; it fixes the CAM's own header stack (2.5 + 1.0 + 2.5 + 6.0) but not the female header height or the MB thickness, which set this number.
2. **Camera module:** the holder's side (`holder`, 8.5?), the barrel/focus-ring diameter (`lens_d`, 7.5?), and the height from the PCB face to the lens tip with the module stuck down (the model assumes sd_h + tape + mod_h = **8.25 mm**).
3. **Lens position:** from the SD-end edge and from the IO0-side long edge to the lens centre (`lens_xy`, assumed 10.4 / 13.5 mm). The module is only taped down, so also check that it is square to the board.
4. **MB overhang and buttons:** how far the MB (with its USB receptacle) sticks out past the ESP32-CAM at the USB end (assumed 2.3 + 0.6 mm), and the IO0/RST button centres from the MB's USB end (assumed 7.0 mm).
5. **ESP32-CAM RST button** (back of the CAM, by the 5V pin; the user located it on the real board, the exact centre is assumed): its centre from the SD-end edge and from the IO0-side long edge (`cam_rst_pos`, assumed 22.1 / 5.8 mm, i.e. one 5V-pin pitch position, 3.7 mm inboard of the pin row), and the button top above the PCB (`cam_rst_h`, assumed 1.5 mm). Coupon piece 3 checks it. If you move it far, the `assert()`s tell you whether the channel still clears the headers and the MB; `rst_entry` (where it leaves the wall) and `rst_a` (its angle) steer it.

Also worth a glance: the MB's back face should be flat between the header rows at X ≈ 27–29 mm from the CAM's SD end, where the cross rib touches it. The CAM's camera-side face should be free in the 2.6 mm corners at the SD end and in the strip 0.3–3.5 mm from the antenna end, where the posts touch it.

## Fit test first

`test_coupon_lite.stl` (about 1 h 30 min and 12.4 g; 4 pieces) cuts the features where size matters out of the real parts, each in its real print orientation. There are no press or snap fits left to test, so it checks clearances and the inserts:

1. **Cap, SD end and lens:** the hood cone, lens bore, camera seat and clip, two board posts, the lip and two M3 clearance holes.
2. **Body, SD end:** the two SD-end shoulders (inserts A1, A2) and the open microSD slot with its flare and brow. Screw 1 onto 2: that is the real cap joint.
3. **Body, USB end:** the micro-USB opening, the IO0 slot and pin hole (check that a paper clip clicks IO0), an MB ledge, and the angled channel to the ESP32-CAM's own RST button.
4. **Body, top boss:** stem insert B.

The GoPro fingers are identical to the Pi case's (coupon F there), or print the stem (56 min, 8.4 g, no brim).

**Check:**
* **Camera clip:** the camera module drops into the clip without force and sits flat. A little side play (0.35 mm per side) is intended.
* **Cap joint:** the lip of 1 drops between the walls of 2 without force; 2 × M3 × 8 pull it flat.
* **SD slot:** open and clean, no strings across it; a card slides through.
* **USB plug:** your cable's plug overmold reaches the receptacle through the 12.5 × 8.5 opening.
* **CAM RST:** hold the plugged-together boards in piece 3 (IO0 button in its slot, MB edge under the ledge) and push a straightened paper clip down the angled channel: it must land on the ESP32-CAM's RST and click. If it misses, measure the button (*Measure* 5), set `cam_rst_pos` and re-export.
* **Inserts:** they go in straight and flush.

If the camera module won't drop in, raise `clip_clr`; if the lip binds, raise `tol`; then re-export.

## Parts list

| Qty | Part | Where | Hole |
|---|---|---|---|
| 1 each | Printed: **body, cap, stem** (3 pieces) | | |
| 6 | **ruthex M3 × 5.7** heat-set insert (RX-M3x5.7) | A1–A4: body corner shoulders (cap screws); B1, B2: body top bosses (stem screws) | Ø4.0 × 6.7 |
| 4 | **M3 × 8** button-head screw (ISO 7380, A2) | Cap → shoulders A1–A4, from below | cap Ø3.6 |
| 2 | **M3 × 8** button-head screw (ISO 7380, A2) | Stem → top bosses B1, B2, from above | stem Ø3.6 |
| 1 | **M5 GoPro thumb screw** (or M5 × 25 + nyloc nut) | Stem fingers ↔ any GoPro 3-prong mount (the same mounts as the Pi case) | Ø5.2 |
| 1 | microSD card (FAT32; the ESP32-CAM is happiest with ≤ 32 GB, class 10) | ESP32-CAM slot | |
| 1 | Micro-USB cable with **data** lines (for flashing), Ø3–4.5 mm, 5 V ≥ 1 A supply (2 A recommended: weak supplies and thin cables cause brown-outs) | MB | |

**Screw lengths (checked by `assert()`):**
* **A:** the cap is 2.0 mm, so an M3 × 8 enters the insert hole 6.0 mm. The insert is 5.7 mm long and the hole 6.7 mm deep, so the screw doesn't bottom out.
* **B:** the stem plate over the boss is 3.0 mm, so the screw enters 5.0 mm.

No other screws are used. Nothing is screwed into the boards. Revision 1 used 4 inserts and 4 screws; this one uses 6 of each (2 more inserts and 2 more M3 × 8 from the same packs), and no window disc.

## Print settings

Use [`hardware/case/print_profiles/trellis_petg_prusaslicer.ini`](../../hardware/case/print_profiles/trellis_petg_prusaslicer.ini): PETG, 0.4 nozzle, 0.2 mm layers, 4 perimeters (≥ 1.8 mm of wall round every insert hole), 25 % infill, no supports. The STLs are already in print orientation.

| Part | Orientation | Notes | Time / filament (PrusaSlicer 2.9, this profile) |
|---|---|---|---|
| Body | Upright, open bottom on the bed | No supports. The ceiling is one ~25 mm bridge (internal, hidden). Every vent is a 45° channel, the openings have short bridges, and the SD slot's flare is 45°. | 2 h 45 min / 23.0 g |
| Cap | Outer (lens) face on the bed | No supports and no bridges: the hood cone is 44° from vertical and runs straight into the lens bore. The posts and the flash baffle are plain vertical walls. | 1 h 00 min / 8.7 g |
| Stem | Standing on its petiole collar (30 × 10.9 mm foot, 3.2 cm² on the bed; 35 mm tall), fingers sideways | Every finger layer runs root to tip, as on the Pi lid's back fingers. The leaf edges rise at ≤ 43°. | 56 min / 8.4 g |

**No part needs a brim, mouse ears or supports.** Bed contact: body 4.9 cm² (full rim of a 59 × 39 mm footprint, 33 mm tall), cap 12.9 cm² (flat), stem 3.2 cm². Clean the bed and use the profile's first-layer settings.

### Logo

The shared Trellis logo is drawn for ≥ 28 mm. The Lite uses it at 22 mm on the RST wall and cleans it up for a 0.4 nozzle: it is debossed 0.6 mm deep, and every groove is thinned by 0.02 mm per side, so the plastic between grooves is ≥ 0.5 mm (`logo_gap_min`). Grooves are ≥ 0.59 mm. `branding = false` removes it.

Revision 1 also had an optional second-colour inlay (13 loose pieces). It is dropped: it was a fourth print of tiny loose parts that had to drop into a 0.15 mm gap, the same kind of fit that failed on the hood and plugs. The deboss reads well on its own; for colour, fill it with paint or a paint pen and wipe the face.

**Whole case:** about 4 h 41 min and 40 g of PETG for the 3 pieces (PrusaSlicer estimates, `trellis_petg_prusaslicer.ini`, no brims). The coupon takes about 1 h 30 min and 12.4 g.

## Insert map

```
 body, seen from BELOW (open side up)           body, seen from ABOVE (top up)
              SD end                                        SD end
      (A2)╭───[SD slot]───╮(A1)                 ╭───────────────────────╮
          │               │                     │  (B1)          (B2)   │  <- top bosses
  RST /   │               │   IO0 /      IO0 /  │      stem saddle      │  RST /
  logo    │               │◄  vent wall  vent   │                       │  logo
  wall    │               │   (pin hole) wall   │                       │  wall
      (A4)╰─────[USB]─────╯(A3)                 ╰────────[USB]──────────╯
              USB end                                       USB end

 A1-A4 = the four corner shoulder lobes: A1, A2 at the SD end, A3, A4 at the USB end;
         A1, A3 on the IO0 side, A2, A4 on the logo side.
 B1, B2 = the two top bosses: B1 on the IO0 side, B2 on the logo side.
```

| Label | Size | Where | Direction | Screw |
|---|---|---|---|---|
| **A1–A4** | ruthex M3 × 5.7, hole Ø4.0 × 6.7 | Body corner shoulders (the four lobes) | From the open bottom, iron pointing up into the shoulder | M3 × 8 through the cap |
| **B1, B2** | ruthex M3 × 5.7, hole Ø4.0 × 6.7 | Body top bosses (Ø8.4 × 5.3 mm) | From the top | M3 × 8 through the stem saddle |

Press the inserts with an iron at ~230 °C (PETG), straight, until flush.

## Assembly

1. **Inserts:** A1–A4 (from below) and B1, B2 (from above), as in the insert map.
2. **Stem:** fit the saddle over the two bosses and fasten 2 × M3 × 8 into B1, B2.
3. **Boards:** plug the ESP32-CAM fully onto the MB. Stick the camera module down on the SD socket, square and centred over the socket (see *Measure* 3). Insert the microSD card.
4. **Into the body:**
   1. Turn the body upside down.
   2. Lower the stack in, MB first, components facing the same way as the body's top. The micro-USB goes to the USB end and the IO0/RST buttons slide down the two side slots.
   3. Push the stack in until the MB touches the ledges. The card should sit behind the open SD slot.
5. **Cap:**
   1. Lower the cap straight on, inner side down, lens boss at the SD end. The lip goes inside the walls, the camera holder drops into the square clip, and the posts meet the board.
   2. Fasten 4 × M3 × 8 into A1–A4, crosswise, snug. If the cap won't sit flush, the stack is taller than assumed: see *Measure* 1.
   3. Nothing else: there is no hood, window, door or plug to fit.
6. **Cable:**
   1. Plug the micro-USB in.
   2. Lead the cable out ~2 cm, then turn it **down** into the clip under the USB opening.
   3. Let it hang in a **drip loop** (a U well below the case) before it rises to the supply. Water running down the cable then drips off at the bottom of the U, not at the plug.
7. **Start:** press **RST** once (paper clip in the hole marked RST on the vent wall, until it clicks). The hotspot appears about 10 s later. Do this after every plug-in and after a power cut.

## Focusing the lens

The OV2640 lens focuses by screwing the barrel in or out. It usually comes set for about 30–50 cm and is often fixed with a dot of glue.

1. **Prepare:** take the case off its mount, power it from USB (press RST once), and open the live view or snapshot page of the Lite firmware on a phone. Place a printed target (text, or a seedling tray) at the real working distance, 0.3–1 m.
2. **Open:** with the case lens-up on the bench, take out the four cap screws (A1–A4) and lift the cap straight off (the hood is part of it). The lens and focus ring are now exposed. The stack stays in the body (lens-up, it rests on the ledges).
3. **Free the lens:** hold the square holder still with one hand. If the barrel is glued, break the glue first with a small twist using fine pliers on the knurled ring (gently, it is plastic). Then turn the barrel:
   * anticlockwise (seen from the front) moves the focus nearer;
   * clockwise moves it farther.
4. **Adjust:** work in ⅛-turn steps, looking at the live view. With 0.3–1 m on the standard lens, you are usually within half a turn of the factory setting.
5. **Lock:** when it's sharp, lock the barrel with a tiny dot of nail varnish or silicone at the thread. Don't use CA: its fumes fog the lens.
6. **Close:** lower the cap straight back on and refit the four screws. The clip and seat put the module back in the same place, so the focus is kept.

## microSD, USB, IO0 and reset (no disassembly)

* **microSD (open slot, no door):** the slot in the SD-end wall stays open. It faces sideways under a 45° drip brow, and the case hangs lens-down, so water running down the wall drips off the brow, not into the slot. Pause photos on the Live tab first.
  1. The card's end is about 2.5 mm inside the outer face, under the camera. Push it in with a pen tip or the paper clip until it clicks: it springs out into the flared slot.
  2. Pull it out with a fingernail or tweezers.
  3. To insert, slide the card in, contacts toward the board (up when the case hangs), and push until it clicks.
  4. Removing the cap also works (4 screws), but is never needed for the card.
* **USB:** it stays plugged in permanently. The opening (12.5 × 8.5 mm) takes the plug overmold. The brow above it and the drip loop keep water off.
* **RST hole (start-up and reset, used every day):** many ESP32-CAM boards don't start by themselves at power-up (EN rises before 3.3 V is stable), so **after every plug-in, and after a power cut, press RST once**; the hotspot appears about 10 s later. The ESP32-CAM's own RST button is a top-push switch on its back, right by the 5V pin, sandwiched between the boards, so no straight pin from a wall can press it. Instead a **Ø1.8 mm channel**, marked **RST** (debossed under it) and with a small drip brow over it, enters the IO0/vent wall just past the end of the header row, next to the IO0 ridge. It runs diagonally down at 35° under the MB, past the end of the female header, and ends on the button top. Push a straightened paper clip (or a SIM tool) all the way in, about 15 mm, until it clicks. A printed push-rod was considered and left out: it would need a captive or friction fit, which is what failed in revision 1.
* **Reflashing without opening the case:** the shield's auto-reset does not work on the prototype unit, and Tinytronics states that **the MB's RST button does not work**. The IO0 button on the MB does work, and the **IO0 pin hole** reaches it: a Ø1.8 mm countersunk hole in a ridge on the IO0/5V-side wall, 10.4 mm from the case's outer USB-end face (the button is ~7 mm from the MB's USB end). To enter flash mode:
  1. Unplug the USB cable.
  2. Press and hold **IO0** through its pin hole with a straightened paper clip (the button is side-push, so push straight in).
  3. Plug the USB back in while still holding IO0, then release. The ESP32 is now in download mode.
  4. Start the upload.
  5. Press RST through the channel (or replug the USB, if your board starts by itself) to run the new firmware.

  Without unplugging: hold IO0 with one paper clip, press and release RST with a second one down the angled channel, release IO0, upload, then press RST again.
* **Reset / start-up:** press the CAM's RST through the hole marked RST: once after every plug-in, and whenever you want to restart the camera. The straight pin hole on the opposite (logo) wall presses the MB's RST button; it does nothing on Tinytronics shields and is kept only for MB versions where RST is wired.
* **Status LED:** the red status LED (GPIO33, used by the Lite firmware) is on the ESP32-CAM's back, between the boards and behind the MB's header strip. A light pipe isn't practical there: at most a faint glow shows through the IO0-side vents. Use the web page for status.
* **Flash LED:** blocked by solid plastic. The cap has no hole under the LED and a closed baffle box round it, so nothing has to be fitted. The Lite firmware keeps GPIO4 off (the microSD runs in 1-bit mode, so the LED doesn't flicker on card writes) unless *Fill light* is turned on in Settings. In this case leave *Fill light* off: it would only light the inside of the case.

## Mounting

* **Same mounts as the Pi case:** any GoPro 3-prong mount or arm, with the M5 thumb screw. The bolt sits over the centre of mass, so the case hangs plumb, lens down. The tilt hinge (bolt axis across the case) aims it.
* **Tightening:** **finger-tight + ¼ turn**, as for the Pi case. The case weighs about 56 g with the boards, so the clamp only needs a tiny fraction of its friction to hold it.
* **Placement:**
  * Keep the side vents and the USB end facing sideways or down, never up.
  * Don't hang the case directly under a mister nozzle.
  * Leave ≥ 2 cm of air around the vents.
* **Inspection:** monthly, look at the finger roots for whitening or cracks (as for the Pi case), and check that the drip loop is still lower than the plug.

## Design checks done

* **Manifold:** every STL is a single closed manifold solid (no non-manifold edges; checked with a numpy edge count).
* **Bed contact:** measured from the STLs, as listed under *Print settings*. No brims are needed.
* **No tolerance-dependent joints:** no snap, press or friction fit, no hook; every joint is an M3 screw into an insert. An `assert()` checks that every sliding clearance is ≥ 0.3–0.4 mm per side.
* **`assert()`s in the SCAD:**
  * No added metal within 5 mm of the PCB antenna (actual minimum 9.9 mm).
  * Screw lengths A/B fit their insert holes.
  * The stem insert hole doesn't break into the cavity.
  * There are ≥ 1.8 mm (4 perimeters) round every cap insert and between it and the cavity corner.
  * The top roll leaves ≥ 2 mm of wall.
  * The hood cone meets the lens bore inside the boss, leaves ≥ 1.6 mm of boss wall, stays ≥ 2 mm from the cap edge and overhangs ≤ 45°.
  * The MB ledges miss the header tails.
  * The clip is tall enough, and the flash baffle clears the PCB.
  * The stem collar clears the body top.
  * The SD slot's flare stays under its brow.
  * The CAM RST channel: the paper clip clears the header rows, stays under the MB, misses the IO0 button slot, and its outer hole stays below the top roll.
  * The logo fits the wall's flat band, and the deboss leaves ≥ 1.6 mm of wall.
* **Previews:** inspected for the fit of the boards, openings and parts.

## Open issues

1. **Board heights and the MB offset are assumed** (see *Measure*). They set the cap posts, ledges, USB and button heights. Adjust `male_spacer`, `hdr_h`, `mb_t`, `mod_h`, `holder_h`, `mb_x0` and `btn_from_end` and re-export.
2. **Camera placement:** the clip forces the module to the designed spot. If your module is stuck far off (> 1 mm), re-stick it square and centred over the SD socket.
3. **Logo size:** the logo is 22 mm tall, below the shared logo's 28 mm minimum. The Lite cleans it up for printing instead (see *Logo*): the deboss gaps are ≥ 0.5 mm. Turn it off with `branding = false`.
4. **Image orientation:** set the camera's flip/mirror in the Lite firmware to match how the case hangs. Seen from below with the USB end up, the image is as on the board's pinout drawing.
5. **Cap screws:** four, one per corner. A3, A4 at the USB end are 9.9 mm from the antenna zone and below the board; if your Wi-Fi range is marginal, you can leave those two screws out (the SD-end pair and the lip still hold the cap).
6. **CAM RST position:** the user found the button by the 5V pin on the real board; its exact centre is assumed. Check it with coupon piece 3 before printing the body.
7. **Not yet printed:** revision 2 is checked in the model and the slicer, not yet on a printer. Print the coupon first.
