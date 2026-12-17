# Trellis Cam: 3D print settings

How to print the Trellis Cam case so that it fits, holds its inserts and survives a humid grow room (20–30 °C, high RH, possible misting, under LED lights). It covers the Pi 5 case in this folder (prototype: **`body_wide.stl` + `lid_wide.stl`** for the Camera Module 3 Wide) and the variants in section 9.

Design and assembly notes are in [`README.md`](README.md). The numbers here come from `trellis_case.scad` and from slicing the shipped STLs with the PrusaSlicer 2.9.7 CLI. Recommendations marked **(unverified)** have not been tested on a real print of this case.

**Files**

| File | What |
|---|---|
| `PRINTING.md` | This guide |
| [`test_coupon.scad`](test_coupon.scad) / `test_coupon.stl` | Fit-test coupon: every critical hole and the GoPro fingers, in the real print orientation. About 1 h and 9 g (section 4). |
| [`print_profiles/trellis_petg_prusaslicer.ini`](print_profiles/trellis_petg_prusaslicer.ini) | PrusaSlicer print and filament overrides (loads with `--load` or *File > Import > Import Config*). Used for all the estimates below. |

## Quick card (PETG, 0.4 mm nozzle)

| | |
|---|---|
| Material | **PETG, opaque black or dark grey**, dried |
| Layer / walls | 0.2 mm, **4 perimeters**, 5 top + 5 bottom layers, 25 % gyroid |
| Temperatures | Nozzle 240 °C first layer, then 240–245 °C; bed 80–85 °C (textured PEI) |
| Fan | 30–50 %, bridges 80–100 %, off for the first 3 layers |
| Supports | **None** (both parts are supportless as exported) |
| Brim | **Lid: 4 mm** (93.7 mm tall). Body: none needed. |
| Orientation | As exported. Body front face down, lid top down. Don't rotate either one off the bed plane. |
| Elephant foot compensation | 0.2 mm |
| Before the real print | Print `test_coupon.stl` and check the inserts and the GoPro clamp |
| Time / filament (Wide pair) | ~6 h 50 min on an MK3S/Ender-class printer; **~67 g**. Prototype (Wide + fold 200 + USB opening): ~8 h 20 min, **~80 g** (section 7) |

---

## 1. Material

| Material | Use? | Why |
|---|---|---|
| **PETG** | **Recommended** | Glass transition ~75–80 °C, so it won't creep at 30 °C ambient plus the Pi's heat. It absorbs very little water and tolerates condensation and misting. It holds heat-set inserts without relaxing. It prints without an enclosure. Its UV resistance is moderate, which is fine under grow LEDs (most emit little or no UV; some full-spectrum boards add UV-A, **unverified** for yours). |
| ASA (or ABS) | Alternative | Better UV and heat resistance. Needs an **enclosure**, 240–260 °C nozzle, 95–110 °C bed, little fan, and ventilation for the fumes. It shrinks more than PETG, so print the coupon first and expect to adjust the insert holes or `tol` **(unverified)**. Insert iron ~240–260 °C. |
| PLA | **Fit test only** | It softens from ~55 °C. Inside a closed box next to the Pi 5 it creeps under the screw and insert load, so the inserts loosen and the 92 mm front wall bows. Fine for a cheap first check of the Pi, camera and ribbon fit. |
| PETG-CF / matte PETG | OK | Matte surface, less glare. CF filament is abrasive, so it needs a hardened nozzle. It's often slightly weaker in layer adhesion, so keep 4 perimeters. |
| TPU, translucent or "glow" filament | No | Translucent filament lets light into the lens area (flare, haze) and shows LEDs through the walls. |

**Colour**

| Choice | Pro | Con |
|---|---|---|
| **Black / dark grey, opaque (recommended)** | No light leaks through 2–3 mm walls. The lens bore and cone don't reflect stray light. Hides dirt. | Absorbs a little more LED light. Under grow LEDs (no sun) the heating effect is small next to the Pi's own ~3–5 W **(unverified estimate)**. |
| White exterior | Reflects light, so it runs a bit cooler in sun. Disappears visually in a white grow tent. | Many white PETGs are **slightly translucent** at 2 mm. It needs a dark bore and cone (paint or marker) to avoid flare. Two-colour printing isn't worth it for this part. |
| Matte finish | Less glare in other cameras' shots and less reflection near the lens | Same as its base colour |

If you have only white or light filament, check it with the torch test (section 6) and blacken the lens bore, cone and window pocket with a permanent marker.

**Drying.** PETG absorbs moisture, and wet PETG strings, pops and gives weak, rough layers. Dry the spool at **65 °C for 4–6 h** (filament dryer, or an oven you have checked with a thermometer; follow the spool label if it says otherwise). Store it sealed with desiccant, **not in the grow room**. Signs of wet filament: crackling at the nozzle, fine hairs everywhere, a rough surface.

## 2. Settings

### 2.1 Printer-agnostic values

| Setting | Value | Why / notes |
|---|---|---|
| Nozzle | 0.4 mm | All widths below assume 0.4. |
| Layer height | 0.2 mm (first layer 0.2) | 0.15 mm gives no real benefit (the parts are not cosmetic) and adds ~30 % time. |
| Line width | 0.45 (first layer 0.42–0.5) | |
| **Perimeters / walls** | **4** | See 2.2: with 4 the 2 mm shell walls, the bosses, the standoffs and the 3 mm GoPro fingers all print **100 % solid**. |
| Top / bottom layers | 5 / 5 (1.0 mm) | The lid top (2 mm) and front wall (3 mm) lie flat, so they come out almost solid anyway. |
| Infill | 25 % gyroid (20–30 % is fine) | Only the solid-ish front wall plate and the thickest blocks contain any infill, so the infill % hardly changes the weight. |
| Nozzle temperature | 240 °C first layer, 240–245 °C after | Use the spool's range. Go hotter (+5 °C) for layer strength on the fingers, cooler (−5 °C) if it strings. |
| Bed temperature | 80–85 °C (70 °C on some textured sheets) | Hotter beds make PETG stick too well to smooth PEI. |
| Part cooling fan | 30–50 %; bridges 80–100 %; 0 % for layers 1–3 | Too much fan weakens the layer bond (fingers!). Too little sags the bridges. |
| Min layer time | 15–20 s | The upper layers of the lid are small. |
| Speeds (bed-slinger, MK3S, Ender) | outer wall 25, inner wall 40, infill 60, top 30, bridge 25, first layer 20 mm/s; max ~8 mm³/s | PETG likes slower outer walls. |
| Speeds (MK4, Bambu, Core XY) | Stock PETG profile, outer wall ≤ 60–80 mm/s, max 10–12 mm³/s (≥ 15 for "HF" PETG) | |
| Retraction, direct drive | 0.6–1.0 mm at 35–40 mm/s, wipe on, Z-hop 0–0.2 mm | More retraction doesn't help PETG; drier filament and lower temperature do. |
| Retraction, Bowden (stock Ender-3) | 4–6 mm at 35–45 mm/s **(unverified for your extruder: run a retraction test)** | |
| Travel | Avoid crossing perimeters / combing "within infill" | Fewer strings across the vent slots and bore |
| Seam | **Aligned / rear, painted away from the GoPro fingers and the lid's side walls** | A seam blob on a finger face makes it tight in the clamp. Good places: the lid's back wall (rotate the lid so its back wall faces +Y, then "rear"), sharp inside corners of the body. |
| **Elephant foot compensation** | **0.2 mm** (0.1–0.3) | First-layer flare hits three fit-critical faces: the **GoPro finger edges** (bed side), the **window pocket** (Ø15.4, opens on the bed) and the **front-wall outline** (only 0.25 mm clearance to the lid). |
| XY contour (horizontal expansion) | 0 | Don't shrink the whole part: the lid fit is already set by `tol` in the `.scad`. |
| XY hole compensation | 0 at first, then from the coupon (typically +0.05…+0.15 mm) | Only Orca/Bambu/Cura have it (see 2.3). In PrusaSlicer change the `m*_insert_d` values in the `.scad` instead. |
| Supports | Off | |
| Brim | Lid 4 mm; body 0 (optional 3 mm mouse ears around the GoPro fingers) | |
| Ironing | Off | No large visible top surfaces. |

### 2.2 Why 4 perimeters: the walls around the inserts (from `trellis_case.scad`)

At a 0.45 mm line width, 2 perimeters are ~0.85 mm wide, 3 ~1.25 mm and 4 ~1.65 mm.

| Feature | Outer size | Hole (insert OD) | Plastic around the hole | Around the brass after insertion | Perimeters that fit |
|---|---|---|---|---|---|
| Camera boss, M2 (body, 4×) | Ø5.5 (`boss_d`) | Ø3.2 (3.6) | **1.15 mm** | **0.95 mm** | **2** + gap fill: solid, but thin (see note) |
| Pi standoff, M2.5 (lid, 4×) | Ø7 (`so_d`) | Ø4.0 (4.6) | 1.5 mm | 1.2 mm | 3: solid |
| Lid screw block, M3 (lid, 3×) | 7 × 8 (`blk_w × blk_l`), merged with the side/back wall on one side | Ø4.0 (4.6) | ≥ 1.5 mm (≥ 2 mm on the long side) | ≥ 1.2 mm | 3–4: solid |
| Shell walls | 2.0 (`wall`, `top_t`, `floor_t`), front 3.0 (`front_t`) | – | – | – | 4 per side reach the middle: solid |
| GoPro fingers | 3.0 thick (`prong_t`) | M5 Ø5.2 | – | – | 4 per side: solid |

The "≥ 3 perimeters around every insert" rule is met for the M2.5 and M3 inserts. It **can't** be met for the M2 camera bosses with any setting: the geometry has room for only 1.15 mm of plastic. They still print solid, but leave ~0.95 mm around the brass. Treat them gently (iron at the low end, section 5). A design fix is listed at the end. Use 4 perimeters (not 3) so the bosses, standoffs and fingers never get infill gaps, whatever the slicer's rounding.

### 2.3 Setting names by slicer

| Value | PrusaSlicer | OrcaSlicer / Bambu Studio | Cura |
|---|---|---|---|
| 4 perimeters | Print > Layers and perimeters > **Perimeters** | Strength > **Wall loops** | Walls > **Wall Line Count** |
| 5 / 5 shells | **Solid layers** Top / Bottom | **Top / Bottom shell layers** | **Top Layers / Bottom Layers** |
| 25 % gyroid | Infill > **Fill density / Fill pattern** | **Sparse infill density / pattern** | **Infill Density / Infill Pattern** |
| Seam | Layers and perimeters > **Seam position** (Rear/Aligned) + seam painting | Quality > **Seam position** (Back/Aligned) + seam painting | **Z Seam Alignment** (User Specified / Sharpest Corner), **Seam Corner Preference** |
| Elephant foot 0.2 | Advanced > **Elephant foot compensation** | Quality > **Elephant foot compensation** | **Initial Layer Horizontal Expansion** = −0.2 |
| Hole compensation | – (edit the `.scad`) | Quality > **X-Y hole compensation** | **Hole Horizontal Expansion** (newer Cura versions; **unverified** in 4.x) |
| Contour compensation 0 | **XY Size Compensation** | **X-Y contour compensation** | **Horizontal Expansion** |
| Brim 4 mm (lid) | Skirt and brim > **Brim width** | Others > **Brim type / Brim width** | **Build Plate Adhesion Type** = Brim, **Brim Width** |
| No supports | Support material > off | Support > **Enable support** off | **Generate Support** off |
| Retraction | Printer > Extruder > **Retraction length / Lift Z / Wipe** (or filament overrides) | Filament > **Retraction length / Z hop / Wipe** | **Retraction Distance / Retraction Speed / Z Hop When Retracted** |
| Travel | **Avoid crossing perimeters** | **Avoid crossing walls** | **Combing Mode** = Within Infill |
| Fan | Filament > Cooling: **Min/Max fan**, **Bridges fan speed**, **Disable fan for first 3 layers** | Filament > Cooling: **Fan speed min/max**, **Overhang/Bridge fan**, **No cooling for the first 3 layers** | **Fan Speed**, **Initial Fan Speed**, **Regular Fan Speed at Layer** = 4 |

**Starting profiles per printer** (then change only what the table above says):

| Printer | Start from | Notes |
|---|---|---|
| Prusa MK4/MK4S, MK3S/MK3S+ | *0.20mm QUALITY* + *Prusament PETG* (or *Generic PETG*), or load `print_profiles/trellis_petg_prusaslicer.ini` on top | Textured sheet for PETG; on the smooth sheet use a release agent (below). |
| Bambu P1S / X1C / A1 | *0.20mm Standard* + *Bambu PETG HF / Generic PETG* | Textured PEI plate; set wall loops to 4. The A1 is a bed-slinger: put the lid's 66 mm side along the bed's Y motion. P1S/X1C: **open the door or lift the lid** for PETG to avoid heat creep **(Bambu's usual advice for PETG, unverified for your firmware)**. |
| Ender-3 class (Bowden) | Cura *Standard Quality 0.2* + *Generic PETG* | Lower the speeds to the bed-slinger row, tune the retraction, level carefully. Strings are the main fight. |

### 2.4 Bed adhesion (PETG)

| Surface | Use |
|---|---|
| **Textured PEI** | Best choice: no release agent, the part pops off when cool. |
| Smooth PEI | PETG can **bond and tear chunks out of the PEI**. Use a thin glue-stick layer or a release agent (e.g. window cleaner wipe, then glue stick). Let the bed cool before removing the part. |
| Glass | Glue stick as a release layer. |
| First layer | 20 mm/s, slightly **less** squish than for PLA (PETG sticks to the nozzle if squished hard). |

### 2.5 Mount strength: settings for the GoPro fingers

The fingers carry the whole camera, so give their region a little more than the rest of the case. They are **already** oriented for strength (layers run root to tip in both parts), and with 4 perimeters the 3 mm fingers already print solid. These settings make the pad under the fingers solid too and improve layer bonding there.

| Setting | Mount region | Why |
|---|---|---|
| Perimeters | **6** (modifier) | The pad + wall under the fingers is 4.5 mm thick. 6 × 0.45 mm per side makes it solid perimeter, with no infill boundary at the root. |
| Infill | **100 %** (modifier; rectilinear or gyroid) | No sparse infill anywhere in the load path |
| Nozzle temperature | **+5 °C** (245–250 °C), whole print | Better layer bond. PrusaSlicer can't change temperature for a region, so raise it for the whole job (the case doesn't mind). |
| Part cooling fan | **≤ 30 %** over the fingers' layers | Less fan = stronger layers. See below for how to limit it to those layers. |
| Speed | Outer wall ≤ 25 mm/s over the fingers | Hotter, slower lines bond better |
| Seam | Not on a finger face (paint it onto the back wall or a corner) | A seam blob on a finger face makes the clamp tight |

**PrusaSlicer modifier (2 min):**
1. Load the part (lid for the default back mount; body for `mount_pos="bottom"`).
2. Right-click it > **Add modifier > Box**. Scale and move the box so it encloses the fingers, the pad and the wall behind the pad. For the default lid: about **25 × 30 × 45 mm** (X × Y × Z) over the fingers, from the finger tips into the back wall. In the 3D view the box shows as a transparent volume; just make sure it covers the fingers and the pad.
3. Select the modifier > right-click > **Add settings > Layers and perimeters > Perimeters = 6**, and **Add settings > Infill > Fill density = 100 %**.
4. **Fan (optional):** in the Preview, find the first and last layer of the fingers on the vertical slider. Click the **+** icon > **Add custom G-code**: `M106 S77` (30 %) at the first finger layer, and your normal fan value (e.g. `M106 S102` for 40 %) after the last one. For the default lid that is about **z 19–61 mm**. For the bottom-mount body the fingers span most of the body's height, so set the filament's max fan to 30–40 % for the whole job instead.

Effect: the modifier region is ~5 cm³ and already mostly solid at 4 perimeters, so expect well under 1 g extra **(estimate, not sliced: the CLI cannot place modifiers)**.

**Elephant foot:** the bottom-mount fingers now have a 0.4 mm chamfer on their bed edges (`ef_chamfer`), so slicer compensation no longer decides the clamp fit there. Keep the 0.2 mm compensation for the rest of the body. The back fingers never touch the bed.

**After printing:** check the finger faces and the hole with the real clamp (section 6). Then look at the finger roots against the light. A pale line (stress whitening), a gap between layers or a missing fillet means reprint. Don't try to fix it with glue.

## 3. Orientation and printability (Pi 5 case)

Both STLs are exported in print orientation. **Don't re-orient them.** Note that the **body lies flat** (36.9 mm tall; Wide 38.2 mm; fold-200 47.9 / 49.2 mm), while the **lid is the tall part** (93.7 mm on a 40.4 × 66 mm footprint, Wide stub; fold-200 Wide 51.5 × 66 mm).

| Part | Orientation | Print height / bed contact | Why |
|---|---|---|---|
| **Body** | Front face down | 33.4 / 34.7 (Wide) mm; footprint 91 × 62 mm (108 × 62 with `bottom` fingers); ~55 cm² contact | Lens bore, cone and window pocket come out round and true. The camera bosses and insert holes are vertical. With `mount_pos="bottom"` the GoPro fingers lie with their layers along the finger length (strong in bending) and their flat edge on the bed; the default back fingers are on the lid. |
| **Lid** | Top down | 93.7 mm; ~24 cm² contact | The top is a flat first layer. All four walls grow straight up. Standoffs, screw blocks and vents were all drawn for this direction. The back GoPro fingers (default) stand on edge, so their layers also run root to tip. |

**Overhangs and bridges (checked in the `.scad`; PrusaSlicer reports no support needed for any of the 8 STLs):**

| Part | Feature | In print | Verdict |
|---|---|---|---|
| Body | Window pocket Ø15.4 × 1.2 | Opens on the bed; 0.8 mm ring ledge to the cone | OK (watch the elephant foot) |
| Body | Lens cone and bore (Ø8 std / Ø9 Wide) | 45° cone narrowing upward, then a vertical bore | OK |
| Body | Camera bosses + M2 insert holes | Vertical, open at the top | OK |
| Body | microSD slot 3 × 13 | Through the floor, which stands vertical: **13 mm bridge** | OK; may sag 0.1–0.3 mm, so trim if the card catches |
| Body | microSD thumb scoop (1.2 deep) | 13 mm roof, 1.2 deep | OK |
| Body | Floor vents 6 × 2 | **2 mm bridges** | OK |
| Body | M3 clearance Ø3.4, pin hole Ø2.2 + cone, LED Ø2.5 | Small horizontal holes | OK, slight teardrop sag |
| Body (`mount_pos="bottom"`) | GoPro fingers | Vertical plates, flat edge on the bed (0.4 mm elephant-foot chamfer), 45° chamfer under the round end; M5 Ø5.2 is a horizontal hole | OK; the hole top may droop ~0.1 mm (a 5.2 mm drill clears it) |
| Lid | Pi standoffs Ø7 | Horizontal **teardrops**, point toward the bed (45°) | OK |
| Lid | M2.5 insert holes Ø4.0 × 6.7 | **Horizontal** holes in the standoffs | OK; the roof droops slightly, which the iron melts flat |
| Lid | M3 screw blocks | 45° undersides; insert holes vertical and open at the top | OK |
| Lid | Side vents | 45° slots, 6 mm long | OK |
| Lid | USB-C cutout 8.5 × 13.5 | **8.5 mm bridge** (r 1.5 corners) | OK; sag directly eats the 0.25 mm margin around the 15 W PSU plug, so trim |
| Lid | RTC battery ring | 0.9 mm ledge | OK |
| Lid | Rib under the top | Grows from the bed side | OK |
| Lid | Back GoPro fingers (default) and doubler pad | 45° gusset; pad edges 45° chamfered; R2 lower-root fillet faces up | OK, no support |

**Branding (Trellis Cam badge on the lid top, 0.4 mm deboss; see README *Branding*):**
* The badge is on the face on the bed, so it prints as **recessed first layers**: layers 1–2 have the logo and lettering left open, and layer 3 bridges over them. The widest recess is 4 mm, so these are short bridges 0.4 mm above the bed.
* Keep the first layer well calibrated, because it defines the badge edges. **No ironing needed:** the badge is on the bed side, and ironing only acts on top surfaces. Leave elephant-foot compensation on (0.2 mm); it slightly widens the recesses, which is harmless.
* PrusaSlicer now shows a **"Long bridging extrusions"** stability warning for the lid. It comes from those layer-3 bridge lines: PrusaSlicer runs them across the whole badge, up to 30 mm long, though each unsupported span is at most 4 mm. It is safe to ignore.
  * With auto-supports on, the lid generates exactly the same supports as an unbranded lid (none under the badge).
  * Supports stay **off**.
* **Two-colour (optional, MMU / multi-tool only):** load `branding/inlay_wide_fold200.stl` as a part of the lid object and assign it the second filament.
  * It fills the recess exactly, so the colour change is within layers 1–2 (z 0–0.4 mm).
  * A single-extruder colour swap (M600) **cannot** do this badge: the first 2 layers are mixed colour. Print it one colour, or paint/ink-fill the recess afterwards.
  * Export the inlay for other variants with `-D 'part="inlay"'` and the same options as the lid.

**Brim:** lid **yes, 4 mm**: it is 93.7 mm tall on a 2 mm top, and a tall part on a moving bed wobbles late in the print. Body **no**: it lies on 55 cm². If the GoPro finger edges lift, add small mouse ears (3 mm brim) there only.

## 4. Dimensional check: test coupon first

Print **`test_coupon.stl`** (~1 h, ~9 g; the PrusaSlicer estimate with the profile above) before committing 4–6 h. It is a cut-down body built from the same geometry and printed **front face down** like `body.stl`:

| Mark | Feature | Same as in | Check |
|---|---|---|---|
| A | Lens bore + 45° cone + Ø15.4 window pocket on the bed | Body front | Bore round, pocket edge clean, window disc drops in |
| B | 2 × M2 boss Ø5.5, hole Ø3.2 × 5.0, vertical | Camera bosses | Insert goes in straight, the boss doesn't split |
| C | M3 block 7 × 8, hole Ø4.0 × 6.7, vertical | Lid screw blocks | Insert flush, M3 × 8 holds |
| D | M2.5 teardrop standoff Ø7, hole Ø4.0 × 6.7, **horizontal** | Pi standoffs | Same orientation as in the lid |
| E | Ø3.4 M3 clearance, Ø2.2 pin hole + cone, Ø2.5 LED hole, 3 × 13 microSD slot (13 mm bridge) in a 2 mm vertical wall | Body floor | M3 screw passes freely; a paper clip passes; bridge sag |
| F | 2 GoPro fingers, 3.0 thick, 3.2 gap, Ø5.2 hole | Bottom mount | **Fit your real clamp** with the thumb screw |

The coupon defaults to the Wide bore. For the standard bore: `openscad -o test_coupon.stl -D 'cam_variant="standard"' test_coupon.scad`. The hole sizes are copied from `trellis_case.scad`. If you change them there, change them in the coupon too.

**Hole troubleshooting**

| Symptom | Likely cause | Fix (smallest first) |
|---|---|---|
| Insert needs force, plastic bulges or the boss cracks | Hole small (over-extrusion, sag, elephant foot) or iron too cold | Check the flow/extrusion multiplier; iron +10 °C; XY hole compensation +0.05–0.1; or raise `m2/m25/m3_insert_d` by 0.1–0.2 in the `.scad` |
| Insert spins or pulls out | Hole too big or too shallow a melt | Lower `*_insert_d` by 0.1; push slower so the plastic flows into the knurl |
| Insert sinks below flush | Too hot or pushed too far | Iron −10 °C; stop at flush and hold flat while it cools |
| Lid tight on the body | Elephant foot on the front-wall edge, seam blobs, `tol` too small for your printer | Elephant foot 0.2–0.3; scrape the bed-side edge; `tol` 0.3–0.35 (README) |
| Lid loose or rattles | Under-extrusion or a large `tol` | Calibrate flow; `tol` 0.2 |
| GoPro fingers too tight in the clamp | Elephant foot on the bed edge, seam on a finger face, over-extrusion, brand variation | Deburr the bed edge; move the seam; `prong_t` 2.9 (README); clamps vary by brand |
| GoPro fingers loose or wobble | Thin fingers or a wide clamp | `prong_t` 3.1; tighten the thumb screw |
| M5 screw doesn't pass | Hole droop | Run a 5.2–5.5 mm drill through by hand |
| Window disc won't drop in | Elephant foot inside the pocket | Scrape the first layer with a deburring tool |

## 5. Heat-set inserts

| Where | Qty | Insert | Hole | Orientation while pressing |
|---|---|---|---|---|
| Camera bosses (body) | 4 | ruthex **M2 × 4** (RX-M2x4) | Ø3.2 × 5.0 | Body front face down (as printed), bosses up |
| Pi standoffs (lid back wall) | 4 | ruthex **M2.5 × 5.7** (RX-M2.5x5.7) | Ø4.0 × 6.7 | **Lid lying on its back wall** so the standoffs point up |
| Lid screw blocks (2 front, 1 back) | **3** | ruthex **M3 × 5.7** (RX-M3x5.7) | Ø4.0 × 6.7 | Lid on its top (as printed), open side up |

Holes are insert length + 1 mm deep, so displaced plastic has somewhere to go. Check the hole sizes against the ruthex datasheet for your pack **(the hole values come from the `.scad`; not rechecked against ruthex here)**.

1. **Iron:** 230 °C to start (range **220–245 °C** for PETG) with the matching insert tip. Use **~220 °C for the thin M2 camera bosses**.
2. Set the insert on the hole, small end first. Put the tip in and let the heat do the work: **light pressure, 3–5 s per insert**, straight down. Don't rock it.
3. Stop when it's **~0.2 mm proud**, remove the iron, and press it **flush** with a flat, cool steel object (a screwdriver shaft side, a small steel block). This also squares it.
4. Let it cool for 30 s; don't move the part. Clear any plastic that rose into the thread by threading the screw in by hand.
5. **Pull-out check:** screw in the matching screw and pull and twist firmly by hand. It must not move. Don't torque the M2s hard: the boss wall is ~1 mm.
6. Done when all 11 are flush and square. A tilted insert makes the camera or Pi sit crooked. Reheat it and straighten while hot.

The Pi standoffs are horizontal in print, so the hole roofs may have drooped slightly. The insert melts this away; go slow on the first one.

**Without inserts:** `cam_fix = pi_fix = lid_fix = "selftap"` (see README) gives pilot holes for self-tapping screws.

## 6. Post-processing

| Step | How |
|---|---|
| Strings | A quick heat-gun pass (1–2 s, from 10 cm) or a hobby knife. Clear the **vent slots, lens bore and cone, microSD slot, pin and LED holes, USB-C cutout**. |
| Lens bore | Deburr the bore and the window pocket edge with a countersink or deburring tool. No loose strand may reach into the lens field. Blacken the bore and cone with a permanent marker if the filament is glossy or light-coloured. |
| Elephant foot | Scrape a 0.3 mm chamfer on the body's bed-side outline (lid fit), the finger edges and the window pocket. |
| USB-C cutout | It must clear the plug overmold (13.5 × 8.5 opening; the 15 W PSU leaves only 0.25 mm). Trim the bridge sag. |
| Light-tightness | In a dark room, put a phone torch inside the assembled empty case and look for glow through the walls, gaps at the lid joint, and light near the lens bore. Vents and floor slots will show light; that's expected. Glow **through** a wall means the filament is translucent: paint the inside of the front wall black or reprint. |
| GoPro fit | Fit the real clamp with the thumb screw. It should slide on with light friction and lock without flexing the fingers. |
| Lid fit | Lid drops on with light friction; the front wall's top edge sits in front of the rib (README fit check). |
| Optional sealing | For misting sites: a foam strip or silicone bead along the floor edge, silica gel behind the Pi (README, *Humidity*). **Don't** block the vents. PETG doesn't need a coating. |

## 7. Print time and filament

**Method:** each STL was sliced with the PrusaSlicer 2.9.7 CLI and `print_profiles/trellis_petg_prusaslicer.ini` (0.2 mm, 4 perimeters, 5/5 shells, 25 % gyroid, PETG 1.27 g/cm³, lid with a 4 mm brim, body without).

* **"Conservative":** the profile's speeds (outer wall 25 / inner 40 / infill 60 mm/s, 8 mm³/s) with PrusaSlicer's default machine limits (~1250–1500 mm/s² acceleration). This approximates an MK3S or tuned Ender-3.
* **"Fast":** outer 60 / inner 100 / infill 150 mm/s, 4000 mm/s² acceleration, 12 mm³/s. This approximates an MK4 or Bambu running a PETG profile.

The solid STL volume is computed separately with numpy as a cross-check: the lid prints 100 % solid, the body ~85 %.

**Uncertainty:** grams ±5 % (flow and density vary). Time ±25 %: real printers differ from the estimator, and Bambu/MK4 stock profiles can be faster than "fast".

Re-sliced after the camera-connector-down redesign (2026-12-17; Pi 5 case rows only, the Zero 2 W, HQ and coupon rows are from 2026-12-15). Profile speeds only ("conservative"); the "fast" column of the previous table was not re-sliced, expect about 0.7× these times on a fast printer. Volumes are the solid STL volumes.

| Variant | Part | Solid volume | Filament | Time, conservative |
|---|---|---|---|---|
| **CM3 Wide** | `body_wide.stl` / `lid_wide.stl` | 20.4 / 37.2 cm³ | **21.8 / 47.2 g (~69 g)** | 2 h 10 / 4 h 55 (**~7 h 05**) |
| CM3 standard | `body.stl` / `lid.stl` | 20.4 / 36.5 cm³ | 21.7 / 46.4 g (~68 g) | 2 h 05 / 4 h 50 |
| **Long cable, CM3 Wide** | `body_wide_fold200.stl` / `lid_wide_fold200.stl` | 25.4 / 42.1 cm³ | **27.9 / 53.4 g (~81 g)** | 2 h 52 / 5 h 28 (**~8 h 20**) |
| Long cable, CM3 standard | `body_fold200.stl` / `lid_fold200.stl` | 24.8 / 41.7 cm³ | 27.2 / 52.9 g (~80 g) | 2 h 46 / 5 h 26 |
| **Prototype build** (Wide, fold 200, USB opening, side badge) | `body_wide_fold200_usb.stl` / `lid_wide_fold200_usb.stl` | 25.4 / 41.9 cm³ | **27.9 / 53.0 g (~81 g)** | 2 h 52 / 5 h 33 (**~8 h 25**) |
| Same, bio style (**the chosen prototype print**) | `body_wide_fold200_usb_bio.stl` / `lid_wide_fold200_usb_bio.stl` | 25.4 / 54.5 cm³ | **27.8 / 68.6 g (~96 g)** | 2 h 54 / 7 h 41 (**~10 h 35**) |
| Zero 2 W | `zero2w/body.stl` / `lid.stl` (brim on both) | 11.1 / 23.1 cm³ | 13.6 / 29.4 g (~43 g) | 2 h 05 / 3 h 15 |
| HQ | `hq/body.stl` / `lid.stl` | 30.8 / 41.2 cm³ | 31.2 / 52.2 g (~83 g) | 3 h 15 / 5 h 41 |
| HQ accessories | `hq/hood.stl` / `collar.stl` | 5.2 / 3.7 cm³ | 6.4 / 4.7 g | 0 h 35 / 0 h 27 |
| Badge inlay | `branding/inlay_wide_fold200.stl` | 0.16 cm³ | 0.2 g | 2 min |
| Coupon | `test_coupon.stl` | 7.3 cm³ | 8.6 g | ~1 h |

PrusaSlicer reports one stability warning, **"Long bridging extrusions"**, for every lid with the badge on the top (`lid*.stl` except the `_usb`/`_bio` ones, `hq/lid.stl`, `zero2w/lid.stl`): the layer-3 bridges over the badge (section 3), safe to ignore. No other warnings; none of the STLs needs support.

The stub-cable case is now ~66 g (the back mount and its pad add ~5 g to the lid; BOM.md says ~55–70 g). The long-cable case is ~80 g. You can print both parts in one job; the time is about the same as printing them one after the other.

## 8. Troubleshooting

| Problem | Where it shows | Fix |
|---|---|---|
| Warping or lifting corners | Lid top corners, GoPro finger edges | Clean the bed (dish soap), bed 80–85 °C, 4 mm brim on the lid, no drafts, fan off for the first 3 layers |
| Stringing | Vents, lens bore, USB-C cutout | **Dry the filament** first; then −5 °C, retraction 0.8 mm (DD), wipe on, avoid crossing perimeters; clean up with a heat gun |
| First layer won't stick / rips the PEI | Everywhere | Textured PEI; on smooth PEI use glue stick as a release agent; Z offset slightly higher than for PLA |
| Nozzle drags, blobs on top | Lid upper layers, body bosses | Less squish, Z-hop 0.2, slightly lower flow (0.95) |
| Layer splitting / delamination | GoPro fingers, tall lid walls | Hotter (+5–10 °C), fan ≤ 40 %, slower; dry the filament; no drafts or open-frame cold air |
| Under-extrusion or gaps in thin walls | Camera bosses (1.15 mm wall), vent ribs | Check the flow; make sure the slicer doesn't drop gap fill ("thin walls"/"detect thin wall" on in Orca/Cura if gaps appear); 4 perimeters |
| Blobs or zits near the lens bore | Cone and bore | Move the seam away (paint it); retraction with wipe; lower temperature; deburr |
| Sagging bridges | microSD slot, USB-C cutout | Bridge fan 80–100 %, bridge speed 20–25 mm/s; trim |
| Elephant foot | Lid–body fit, fingers, window pocket | Compensation 0.2–0.3, slightly higher first-layer Z, bed 5 °C cooler |
| Lid wobbles late in the print | Top of the lid (93.7 mm) | Brim, slower outer walls, on bed-slingers put the 66 mm side along Y |
| Inserts loose after a few weeks | Any | Material was PLA, or the hole was oversized; reprint in PETG, or lower `*_insert_d` 0.1 |

## 9. Variants: print both parts from the same one

| Variant | Files | Differences that matter for printing |
|---|---|---|
| CM3 standard | `body.stl` + `lid.stl` | Bore Ø8; case 39.1 mm deep; camera bosses 5.7 mm |
| **CM3 Wide (prototype)** | **`body_wide.stl` + `lid_wide.stl`** | Bore Ø9; case 40.4 mm deep (1.3 mm more); camera bosses 7.0 mm. A Wide body does not fit a standard lid. |
| **Long cable (official 150/200 mm), CM3 Wide** | **`body_wide_fold200.stl` + `lid_wide_fold200.stl`** | See README *Long-cable variant*. Case **51.5 mm** deep (11 mm more), so the body prints **49.2 mm tall** (front face down) and the lid has a 51.5 × 66 mm top on the bed. The body carries a ribbon cage below the camera: 1.6 mm side fences and wedge lips behind run 2. They grow off the front wall and floor at ≤ 45°, and the lips start with a 0.8 mm overhang, so no support is needed. Lid: same settings and 4 mm brim. The body still lies on its whole front face, so it needs no brim. **Deburr the fence and lip edges** (the ribbon rubs on them). Doesn't fit the non-fold parts. |
| Long cable, CM3 standard | `body_fold200.stl` + `lid_fold200.stl` | As above, 50.2 mm deep. |
| Pi Zero 2 W | `zero2w/body.stl` + `zero2w/lid.stl` | Older design, 4 M3 lid inserts. Here the **body** is the tall part (82 mm on an 11 cm² footprint): **brim on the body**. Same settings otherwise. See `zero2w/README.md`. |
| HQ camera (in progress) | `hq/` | Draft. Bigger (lid ~94 mm tall on 62 × 75 mm) and heavier (~80 g). Extra printable `hood` and `collar` parts; a horizontal M3 side screw; a thicker 4 mm front wall. The `.scad` uses the same teardrop "solid point to the bed, holes point up" rules. **Check `hq/README.md` when it is finished** for orientation, inserts and brim. |

Re-exported STLs (Active Cooler, bottom mount, `quarter20`, self-tap) keep the same orientation and settings. Re-slice and re-check for support warnings.

### 9.1 Bio-inspired style (`style = "bio"`)

Same profile, orientation and settings as classic: body front face down, lid top down with a 4 mm brim, supports off. Files: **`body_wide_fold200_usb_bio.stl` / `lid_wide_fold200_usb_bio.stl`** (the prototype print). Sliced with `print_profiles/trellis_petg_prusaslicer.ini` and the PrusaSlicer 2.9.7 CLI (Wide, fold-200, USB-A opening, side badge, back mount; camera connector down, `mount_hole_h = 13`; re-sliced 2026-12-17 after the redesign, no warnings):

| Part | Classic | Bio | Change |
|---|---|---|---|
| Body | 27.9 g, 2 h 52 | 27.8 g, 2 h 54 | +1 % time |
| Lid | 53.0 g, 5 h 33 | 68.6 g, 7 h 41 | +29 % g, +38 % time (thicker walls, groove perimeters) |
| **Pair** | **80.9 g, 8 h 25** | **96.4 g, 10 h 35** | **+19 % g, +26 % time** |
| Lid, `texture = "none"` (2026-12-15, before the redesign; not re-sliced) | | 68.3 g, 7 h 25 | pair 96.0 g, 10 h 18: +24 % time |

The vein texture itself costs only ~9 min; most of the extra time is the 1 mm thicker lid walls (`bio_grow`). Without grooves the walls are slightly more solid, so the plain bio lid is 1 g heavier.

* **Mount:** `mount_hole_h` stays 13 on the bio lid (longer fingers were analysed and rejected; case README *Mount FEA*). Print the fingers as in §2.5 and tighten as classic: finger-tight + ¼ turn.
* **USB-A opening:** 21 × 11 mm on the first layer, with a 0.8 mm flare. Keep the first layer clean around it (no elephant foot into the opening); a SanDisk Ultra Fit has ~3 mm per side.
* **Seam:** keep `seam_position = rear`. On the lid the rear is the back face (mount pad and roots), where a seam is not seen. On rounded corners PrusaSlicer would otherwise scatter it; "aligned" also works.
* **Texture and vents:** the vein grooves are 0.5 mm deep and at least 0.8 mm wide; leave "detect thin walls" off. The tapered vent tips are 45-degree channels like the slots: clear strings with a heat gun, not a drill. Don't sand the side walls: it erases the grooves.
* **Lid top:** it is the first layer and stays flat. The roll at the edges starts at 45 degrees, so the 4 mm brim still touches the whole outline.
* **Elephant foot:** scrape the lid's first-layer edge as on classic. The rounded edges hide a small foot better than the sharp classic edge.
* **Floor leaflets:** stand vertical in print and are cut from solid rungs every 8.5 mm; webs are 1.4 mm or more. If a web looks starved, print the body with 0.4 mm lines (no thinner).

## Design notes for the next `.scad` revision (not applied)

1. **M2 camera bosses are thin:** Ø5.5 around a Ø3.2 hole leaves 1.15 mm, or ~0.95 mm around the brass. `boss_d` 6.5 would give ~1.45 mm. Check the CM3's front-side parts around the mounting holes first **(unverified)**.
2. **Elephant-foot chamfer:** a 0.3–0.4 mm 45° chamfer on the body's bed-side outline, the finger bed edges and the window pocket mouth would make the fit independent of slicer compensation.
3. **Pi standoff holes print horizontal.** A small teardrop on the hole roof (point up in print), as the HQ draft does, would keep them round.
