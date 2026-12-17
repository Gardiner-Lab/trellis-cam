# Trellis-CAM Light: case (ESP32-CAM + ESP32-CAM-MB)

This is the parametric, 3D-printable case for the **Trellis-CAM Light**: an AI-Thinker-style **ESP32-CAM** (OV2640 camera, microSD slot) plugged onto an **ESP32-CAM-MB** micro-USB shield and powered from USB 5 V all the time. It hangs 0.3–1 m above a seedling tray in a growth chamber (20–30 °C, high humidity, possible misting, under LED grow lights), with the lens looking straight down.

The Light is an equal build option alongside the Raspberry Pi 5 Trellis Cam ([`hardware/case/`](../../hardware/case/README.md)). It belongs to the same case family, so labs can mix both cameras on the same mounts:

* **Mount:** the same GoPro-style fingers: 2 fingers, 3.0 mm thick, 3.2 mm gap, R7.5 ends, Ø5.2 hole for an M5 thumb screw, 13 mm bolt height, the same root fillets.
* **Fasteners:** the same standard. Every case joint uses ruthex M3 × 5.7 heat-set inserts (Ø4.0 × 6.7 mm holes) and A2 stainless screws. Nothing is screwed through the ESP32-CAM: it has no mounting holes, so a cradle of posts, walls and ledges holds the boards.
* **Style and printing:** the same bio style, made from the same leaf data, the same PETG print profile and the same 15 × 1 mm window disc.

![Assembly](preview.png)

**Printable assembly guide (A4 PDF, inserts, steps, focus, flashing):** [`assembly_guide/Trellis_CAM_Light_Assembly_Guide.pdf`](assembly_guide/Trellis_CAM_Light_Assembly_Guide.pdf)

| File | What |
|---|---|
| `trellis_light_case.scad` | The parametric model. `part = "assembly" \| "exploded" \| "section" \| "body" \| "cap" \| "hood" \| "stem" \| "door" \| "plug" \| "window" \| "inlay"`. Every board dimension and tolerance is a parameter at the top. |
| `test_coupon_light.scad` / `.stl` | Fit-test coupon (1 h 22 min, 11.5 g, no brim). Print it first (see *Fit test first*). |
| `light_body.stl` | Body: an upturned cup with the top and four walls. It holds the board stack and carries the USB, SD, IO0/RST and cable features, the leaf vents, the logo and the two stem bosses. Prints upright. |
| `light_cap.stl` | Cap, the lens face. It carries the camera seat and square clip, the lens bore and window pocket, the board posts, the flash-LED cup and the leaflet vents/drains. Prints face down. |
| `light_hood.stl` | Calyx anti-glare hood. It pushes into the window pocket and clamps the window. Prints mouth down on its lobed flange. |
| `light_stem.stl` | Leaf-shaped saddle with the GoPro fingers. Prints standing on its petiole collar (no brim). |
| `light_door.stl` | Plug for the microSD slot. |
| `light_plug.stl` | Flash-LED plug. It blocks the LED by default; print it in clear PETG to make it a light pipe. |
| `light_window.stl` | 15 × 1 mm disc: a template for cutting the window. |
| `light_inlay.stl` | Optional logo inlay in a second colour (green): 13 loose pieces, 0.15 mm smaller per side than the deboss. |
| `preview.png`, `preview_section.png`, `preview_exploded.png` | Assembly views, the section at the lens axis, and the exploded view (placeholder boards in colour). |

```
openscad -o light_body.stl  -D 'part="body"'  trellis_light_case.scad
openscad -o light_cap.stl   -D 'part="cap"'   trellis_light_case.scad
openscad -o light_hood.stl  -D 'part="hood"'  trellis_light_case.scad
openscad -o light_stem.stl  -D 'part="stem"'  trellis_light_case.scad
openscad -o light_door.stl  -D 'part="door"'  trellis_light_case.scad
openscad -o light_plug.stl  -D 'part="plug"'  trellis_light_case.scad
openscad -o light_window.stl -D 'part="window"' trellis_light_case.scad
openscad -o light_inlay.stl -D 'part="inlay"' trellis_light_case.scad
openscad -o test_coupon_light.stl test_coupon_light.scad      # cuts its body pieces from light_body.stl: export that first
openscad -o preview_section.png --imgsize=1400,1300 --viewall --autocenter --projection=ortho --camera=0,0,0,0,0,0,0 -D 'part="section"' -D 'body_stl="light_body.stl"' trellis_light_case.scad
openscad -o preview_exploded.png --imgsize=1300,1700 --camera=20,13,5,62,0,215,300 -D 'part="exploded"' -D explode=14 -D 'body_stl="light_body.stl"' trellis_light_case.scad
```

(`openscad` is `C:/Program Files/OpenSCAD/openscad.exe`; version 2021.01 was used. The body takes 10–20 min to render (CGAL and the vein cutters). For previews, `body_stl="light_body.stl"` imports the exported body instead. The other parts take seconds to a few minutes.)

**Outer size:**
* **Case:** 53.7 × 39.0 × 28.8 mm (length × width at the SD-end shoulders × height). The USB end is 32.6 mm wide.
* **Hood:** adds 4.5 mm below.
* **Stem:** adds 28.8 mm above, up to the finger tips. The M5 bolt sits 21.3 mm above the case top.
* **Mass:** about 34 g of PETG, plus about 16 g for the boards.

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
   │  ▐SD socket▌  FPC conn.   flash LED        │
SD │door   ▐OV2640▌clip           ▐cup▐       ▐post
   └──post─┴▀▀▀▀▀▀┴─────────leaflet vents──────┴┘ cap (2.0, hooks in at the USB end)
  (A)       ╲ window ╱                         (A) = cap screws into shoulder inserts
             ╲hood ╱  calyx hood (lobed flange = drip points)
```

* **The stack lies flat.** The OV2640 lens points out of the camera side of the ESP32-CAM, at 90° to the board. To look down, the stack lies flat with the ESP32-CAM at the bottom (camera side down) and the MB shield on top of it (its components face down, onto the CAM's pins).
* **Board heights:** the board posts in the cap hold the ESP32-CAM board 11.05 mm above the cap's outer face. Gravity keeps the stack on the posts when the camera hangs. Ledges and a cross rib under the top stop the MB 0.5 mm above its nominal position, so nothing rattles when the case is turned over.
* **Camera mount:** the OV2640 module sits flat on the cap's lens boss, inside a square clip (holder + 0.3 mm, 2 mm tall, with a lead-in), so it can't tilt or shift. Tilt would ruin the focus and framing. The posts press the module 0.2 mm into its foam tape, so it stays seated. The 2.4 mm lens barrel sits in a Ø8.1 bore with its tip 1.0 mm above the window.
* **Window and hood:** the window disc (15 × 1 mm) lies in the pocket in the cap's outer face. The hood's spigot pushes into the same pocket and clamps the window against the ledge, so no glue is needed. The hood's bore is the lens's field of view +5° (`lens_fov = 78°` diagonal, which covers the standard 66–78° OV2640 lenses). It narrows from Ø17.5 at the mouth to Ø6.9 at the window.
* **Water and heat:**
  * **Intake:** cool air enters through the leaflet slots in the cap. They face down, so drips can't fall in, and any condensation drains out of them.
  * **Exhaust:** warm air leaves through the leaf-vein vents on the IO0-side wall. Every vent is a 45° channel with its inner end higher, so there is no straight line of sight, and drips run outward. The open area is 98 mm² in the cap and 146 mm² in the side wall, for an ESP32 that dissipates about 0.5–1 W.
  * **Clearance:** the electronics sit ≥ 7 mm above the cap. Only the plastic camera holder touches it.
* **Antenna:** the ESP32-S module's PCB antenna is at the USB end of the ESP32-CAM. No added metal comes within **26 mm** of it (an `assert()` checks ≥ 5 mm). The only metal near it is the MB's own micro-USB receptacle and plug, which the boards dictate. The plastic over it is 2.2 mm (the top, plus 13 mm of air) and 2.4 mm (the walls). At 2.4 GHz that detunes the antenna only negligibly.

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
| Red status LED (GPIO33) and the CAM's RST button | **Back side**, between the two boards when stacked. The RST button is a top-push switch facing the MB, so no straight pin from a wall can reach it. | photos |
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

Also worth a glance: the MB's back face should be flat between the header rows at X ≈ 27–29 mm from the CAM's SD end, where the cross rib touches it. The CAM's camera-side face should be free in the 2.6 mm corners at the SD end and in the strip 0.3–3.5 mm from the antenna end, where the posts touch it.

## Fit test first

`test_coupon_light.stl` (1 h 22 min, 11.5 g; 8 pieces plus 7 inlay bits) cuts the critical features out of the real parts, each in its real print orientation:

1. **Cap, SD end and lens:** the window pocket, bore, seat and camera clip, two board posts and two M3 clearance holes.
2. **Body, SD end:** the two cap-insert shoulders (inserts A) and the SD slot. Screw 1 onto 2: that is the real cap joint.
3. **Body, USB end:** the micro-USB opening, the IO0 slot and pin hole (check that a paper clip clicks IO0), and an MB ledge.
4. **Body, top boss:** stem insert B.
5. **The real hood, door and plug.**
6. **Logo:** the lower half of the deboss, upright on a foot as on the body, plus the matching inlay pieces. The pieces should drop in with a visible hairline gap. If they are tight, raise `inlay_clearance` or `inlay_efoot`.

The GoPro fingers are identical to the Pi case's (coupon F there), or print the stem (56 min, 8 g, no brim).

**Check:**
* **Camera clip:** the camera module drops into the clip without play and sits flat.
* **Window and hood:** the window disc drops into the pocket. The hood spigot pushes in snugly (`hood_fit`) and holds the window.
* **Door:** it pushes into the SD slot with light friction.
* **USB plug:** your cable's plug overmold reaches the receptacle through the 12.5 × 8.5 opening.
* **Inserts:** they go in straight and flush.
* **Screws:** M3 × 8 pulls the coupon cap tight.

## Parts list

| Qty | Part | Where | Hole |
|---|---|---|---|
| 1 each | Printed: body, cap, hood, stem, door, plug | | |
| 4 | **ruthex M3 × 5.7** heat-set insert (RX-M3x5.7) | A1, A2: body shoulders (cap screws); B1, B2: body top bosses (stem screws) | Ø4.0 × 6.7 |
| 2 | **M3 × 8** button-head screw (ISO 7380, A2) | Cap → shoulders A1, A2, from below | cap Ø3.4 |
| 2 | **M3 × 8** button-head screw (ISO 7380, A2) | Stem → top bosses B1, B2, from above | stem Ø3.4 |
| 1 | **M5 GoPro thumb screw** (or M5 × 25 + nyloc nut) | Stem fingers ↔ any GoPro 3-prong mount (the same mounts as the Pi case) | Ø5.2 |
| 1 | Window disc **Ø15 × 1 mm**: acrylic/PMMA, PET or a cover glass (optional, the same disc as the Pi case) | Cap pocket, clamped by the hood | Ø15.4 × 2.0 pocket |
| 1 | microSD card (FAT32; the ESP32-CAM is happiest with ≤ 32 GB, class 10) | ESP32-CAM slot | |
| 1 | Micro-USB cable with **data** lines (for flashing), Ø3–4.5 mm, 5 V ≥ 1 A supply (2 A recommended: weak supplies and thin cables cause brown-outs) | MB | |
| optional | Second-colour PETG for the logo inlay; clear PETG for a light-pipe plug | | |

**Screw lengths (checked by `assert()`):**
* **A:** the cap is 2.0 mm, so an M3 × 8 enters the insert hole 6.0 mm. The insert is 5.7 mm long and the hole 6.7 mm deep, so the screw doesn't bottom out.
* **B:** the stem plate over the boss is 3.0 mm, so the screw enters 5.0 mm.

No other screws are used. Nothing is screwed into the boards.

## Print settings

Use [`hardware/case/print_profiles/trellis_petg_prusaslicer.ini`](../../hardware/case/print_profiles/trellis_petg_prusaslicer.ini): PETG, 0.4 nozzle, 0.2 mm layers, 4 perimeters (≥ 1.8 mm of wall round every insert hole), 25 % infill, no supports. The STLs are already in print orientation.

| Part | Orientation | Notes | Time / filament (PrusaSlicer 2.9, this profile) |
|---|---|---|---|
| Body | Upright, open bottom on the bed | No supports. The ceiling is one ~25 mm bridge (internal, hidden). Every vent is a 45° channel, the openings have short bridges, and the cap groove has a 45° roof. | 2 h 04 min / 17.7 g |
| Cap | Outer face on the bed | No supports. The window pocket and bore steps are short circular bridges; keep "detect bridging perimeters" on. | 45 min / 6.4 g |
| Hood | Mouth down, on the lobed calyx flange (2.4 cm² on the bed) | The bore wall is 44° from vertical, and the flange fillet is 45°. | 9 min / 1.5 g |
| Stem | Standing on its petiole collar (30 × 10.9 mm foot, 3.2 cm² on the bed; 35 mm tall), fingers sideways | Every finger layer runs root to tip, as on the Pi lid's back fingers. The leaf edges rise at ≤ 43°. | 56 min / 8.4 g |
| Door, plug | Head on the bed | Clear PETG for the plug if you want a light pipe | 4 min, 2 min |
| Inlay (optional) | Face down (visible face on the bed), 0.6 mm = 3 layers | Second colour. See *Logo and inlay* below. | 1 min / 0.1 g |

**No part needs a brim, mouse ears or supports.** Bed contact: body 4.4 cm² (full rim of a 62 × 39 mm footprint, 32 mm tall), cap 13 cm² (flat), stem 3.2 cm², hood 2.4 cm², door and plug on their heads. Clean the bed and use the profile's first-layer settings.

### Logo and inlay

The shared Trellis logo is drawn for ≥ 28 mm. The RST wall's flat band is only 22.8 mm tall, so the Light uses it at 22 mm and cleans it up for a 0.4 nozzle:

* **Deboss** (in the body, 0.6 mm deep): every groove is thinned by 0.02 mm per side, so the plastic between grooves is ≥ 0.5 mm (`logo_gap_min`). Grooves are ≥ 0.59 mm.
* **Inlay** (optional, second colour):
  * **Clearance:** every outline is 0.15 mm per side smaller than the pocket (`inlay_clearance`).
  * **Thin strokes:** features thinner than 0.45 mm after that are left out (`inlay_min`). These are the helix rungs, the tendril curl and a few hooks. They stay as plain grooves in the body colour (the ladder in relief, the vine in colour).
  * **Elephant foot:** the first layer is the visible face and prints on the bed. It is inset by 0.25 mm per side (`inlay_efoot`) so it doesn't flare and the pieces still drop in. On thin strokes the inset is only 0.05 mm, so no feature floats on layer 2.
  * **Fitting:** the inlay is 13 loose pieces. Lay them out with tweezers, press them into the pocket and wick in a drop of thin CA. Coupon piece 6 tests the fit first.
* `branding = false` removes the logo.

**Whole case:** about 4 h 00 min and 35 g of PETG (PrusaSlicer estimates, `trellis_petg_prusaslicer.ini`, no brims). The coupon takes 1 h 22 min and 11.5 g.

## Insert map

```
 body, seen from BELOW (open side up)           body, seen from ABOVE (top up)
              SD end                                        SD end
      (A2)╭───────────────╮(A1)                 ╭───────────────────────╮
          │   [SD door]   │                     │  (B1)          (B2)   │  <- top bosses
  RST /   │               │   IO0 /      IO0 /  │      stem saddle      │  RST /
  logo    │               │◄  vent wall  vent   │                       │  logo
  wall    │               │   (pin hole) wall   │                       │  wall
          └─────[USB]─────┘                     └────────[USB]──────────┘
              USB end                                       USB end

 A1, A2 = the two shoulder lobes, both at the SD end: A1 on the IO0 side, A2 on the logo side.
 B1, B2 = the two top bosses: B1 on the IO0 side, B2 on the logo side.
```

| Label | Size | Where | Direction | Screw |
|---|---|---|---|---|
| **A1, A2** | ruthex M3 × 5.7, hole Ø4.0 × 6.7 | Body shoulders at the SD end (the two lobes) | From the open bottom, iron pointing up into the shoulder | M3 × 8 through the cap |
| **B1, B2** | ruthex M3 × 5.7, hole Ø4.0 × 6.7 | Body top bosses (Ø8.4 × 5.3 mm) | From the top | M3 × 8 through the stem saddle |

Press the inserts with an iron at ~230 °C (PETG), straight, until flush.

## Assembly

1. **Inserts:** A1, A2 (from below) and B1, B2 (from above), as in the insert map.
2. **Window:** clean the disc, drop it into the cap's outer pocket, and push the hood in until it clamps the window. A thin silicone or O-ring ring under the hood spigot makes the seal dust- and mist-tight. Without a window, the hood still pushes in.
3. **Flash plug:** push the plug up into the hole under the flash-LED cup from outside. An opaque plug blocks the LED (the default). This matters: GPIO4 drives the flash and is also SD DATA1, so the LED flickers on every SD write.
4. **Stem:** fit the saddle over the two bosses and fasten 2 × M3 × 8 into B1, B2.
5. **Boards:** plug the ESP32-CAM fully onto the MB. Stick the camera module down on the SD socket, square and centred over the socket (see *Measure* 3). Insert the microSD card.
6. **Into the body:**
   1. Turn the body upside down.
   2. Lower the stack in, MB first, components facing the same way as the body's top. The micro-USB goes to the USB end and the IO0/RST buttons slide down the two side slots.
   3. Push the stack in until the MB touches the ledges. The SD socket should face the SD door.
7. **Cap:**
   1. Hook the cap's lip tongue into the groove in the USB-end wall.
   2. Swing the SD end down. The camera holder drops into the square clip and the posts meet the board.
   3. Fasten 2 × M3 × 8 into A1, A2. If the cap won't close flush, the stack is taller than assumed: see *Measure* 1.
8. **Door:** push the SD door into its slot.
9. **Cable:**
   1. Plug the micro-USB in.
   2. Lead the cable out ~2 cm, then turn it **down** into the clip under the USB opening.
   3. Let it hang in a **drip loop** (a U well below the case) before it rises to the supply. Water running down the cable then drips off at the bottom of the U, not at the plug.

## Focusing the lens

The OV2640 lens focuses by screwing the barrel in or out. It usually comes set for about 30–50 cm and is often fixed with a dot of glue.

1. **Prepare:** take the case off its mount, power it from USB, and open the live view or snapshot page of the Light firmware on a phone. Place a printed target (text, or a seedling tray) at the real working distance, 0.3–1 m.
2. **Open:** with the case lens-up on the bench, take out the two cap screws (A) and lift the cap off at the SD end. The lens and focus ring are now exposed. The stack stays in the body (lens-up, it rests on the ledges).
3. **Free the lens:** hold the square holder still with one hand. If the barrel is glued, break the glue first with a small twist using fine pliers on the knurled ring (gently, it is plastic). Then turn the barrel:
   * anticlockwise (seen from the front) moves the focus nearer;
   * clockwise moves it farther.
4. **Adjust:** work in ⅛-turn steps, looking at the live view. With 0.3–1 m on the standard lens, you are usually within half a turn of the factory setting.
5. **Lock:** when it's sharp, lock the barrel with a tiny dot of nail varnish or silicone at the thread. Don't use CA: its fumes fog the lens.
6. **Close:** refit the cap (hook first, then swing it shut) and the screws. The clip and seat put the module back in the same place, so the focus is kept. The window is flat, so it doesn't shift the focus (≈ 0.3 mm in object space).

## microSD, USB, IO0 and reset (no disassembly)

* **microSD:**
  1. Pull the door out by its tab.
  2. The card's end is just inside the slot, under the camera. Push it in with a fingernail or a pen tip until it clicks, and it springs out.
  3. Refit the door. The drip brow above the slot sheds water from the wall.
* **USB:** it stays plugged in permanently. The opening (12.5 × 8.5 mm) takes the plug overmold. The brow above it and the drip loop keep water off.
* **Reflashing without opening the case:** the shield's auto-reset does not work on the prototype unit, and Tinytronics states that **the MB's RST button does not work**. The ESP32-CAM's own RST button is on its back, between the boards, facing the MB, so it can't be pressed from outside. **Unplugging and replugging the USB is the reset.** The IO0 button on the MB does work, and the **IO0 pin hole** reaches it: a Ø1.8 mm countersunk hole in a ridge on the IO0/5V-side wall, 10.3 mm from the case's outer USB-end face (the button is ~7 mm from the MB's USB end). To enter flash mode:
  1. Unplug the USB cable.
  2. Press and hold **IO0** through its pin hole with a straightened paper clip (the button is side-push, so push straight in).
  3. Plug the USB back in while still holding IO0, then release. The ESP32 is now in download mode.
  4. Start the upload.
  5. Unplug and replug the USB to run the new firmware.
* **Reset:** unplug the USB for a second. The pin hole on the opposite (RST-side) wall presses the MB's RST button. It does nothing on Tinytronics shields and is kept only for MB versions where RST is wired.
* **Status LED:** the red status LED (GPIO33, used by the Light firmware) is on the ESP32-CAM's back, between the boards and behind the MB's header strip. A light pipe isn't practical there: at most a faint glow shows through the IO0-side vents. Use the web page for status.
* **Flash LED:** blocked by default (opaque plug in its cup). For a fill light, print the plug in clear PETG: it becomes a light pipe from the LED to the cap face.

## Mounting

* **Same mounts as the Pi case:** any GoPro 3-prong mount or arm, with the M5 thumb screw. The bolt sits over the centre of mass, so the case hangs plumb, lens down. The tilt hinge (bolt axis across the case) aims it.
* **Tightening:** **finger-tight + ¼ turn**, as for the Pi case. The case weighs about 45 g with the boards, so the clamp only needs a tiny fraction of its friction to hold it.
* **Placement:**
  * Keep the side vents and the USB end facing sideways or down, never up.
  * Don't hang the case directly under a mister nozzle.
  * Leave ≥ 2 cm of air around the vents.
* **Inspection:** monthly, look at the finger roots for whitening or cracks (as for the Pi case), and check that the drip loop is still lower than the plug.

## Design checks done

* **Manifold:** every STL is a single closed manifold solid (one shell, no non-manifold edges; checked with a numpy edge count). The inlay is its logo pieces.
* **Bed contact:** measured from the STLs, as listed under *Print settings*. No brims are needed.
* **`assert()`s in the SCAD:**
  * No added metal within 5 mm of the PCB antenna (actual minimum 26 mm).
  * Screw lengths A/B fit their insert holes.
  * The stem insert hole doesn't break into the cavity.
  * There are ≥ 1.8 mm (4 perimeters) round the cap inserts and between them and the cavity corner.
  * The top roll leaves ≥ 2 mm of wall.
  * The hood clamps the window rim.
  * The bore doesn't vignette, and the lens tip clears the window.
  * The MB ledges miss the header tails.
  * The clip is tall enough, and the flash cup clears the PCB.
  * The stem collar clears the body top.
  * The logo fits the wall's flat band, and the deboss leaves ≥ 1.6 mm of wall.
* **Previews:** inspected for the fit of the boards, openings and parts.

## Open issues

1. **Board heights and the MB offset are assumed** (see *Measure*). They set the cap posts, ledges, USB and button heights. Adjust `male_spacer`, `hdr_h`, `mb_t`, `mod_h`, `holder_h`, `mb_x0` and `btn_from_end` and re-export.
2. **Camera placement:** the clip forces the module to the designed spot. If your module is stuck far off (> 1 mm), re-stick it square and centred over the SD socket.
3. **Logo size:** the logo is 22 mm tall, the most the RST wall takes, which is below the shared logo's 28 mm minimum. The Light cleans it up for printing instead (see *Logo and inlay*): the deboss gaps are ≥ 0.5 mm, the inlay strokes are ≥ 0.45 mm, and the thinnest strokes are left out of the inlay. Turn it off with `branding = false`.
4. **Image orientation:** set the camera's flip/mirror in the Light firmware to match how the case hangs. Seen from below with the USB end up, the image is as on the board's pinout drawing.
5. **Cap screws:** they sit in the two SD-end shoulders only. The USB end is held by the hook (no metal near the antenna).
