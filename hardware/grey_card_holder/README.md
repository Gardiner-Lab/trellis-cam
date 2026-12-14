# Grey / white reference card holder

This is a printed matte-black frame for the **optional** permanent white-balance reference (option 4 in [`docs/calibration/grey_reference/README.md`](../../docs/calibration/grey_reference/README.md)).

- **What it holds:** a commercial grey card, or a printed tab wrapped in white PTFE tape. The card lies flat under 45° lips.
- **Markers:** an ArUco marker sits on each side of the window, so `device/trellis_cam/refpatch.py` finds the patch automatically.
- **Mounting:** on the tray rim, in the soil, or on a height-adjustable stand.
- **Printing:** PETG, supportless. **M3** fasteners only.

![Preview: clip, stake and stand variants](preview.png)

*Front row: seen from the camera side (left marker id 0, right marker id 1, 18 % card in the window). Back row: the same three from behind, showing the clip over a tray rim, the soil stake, and the slotted stand post with its slider.*

## Files

| File | What |
|---|---|
| `holder.scad` | Parametric source (OpenSCAD). It echoes `REFPATCH_LAYOUT` for each insert. |
| `aruco_4x4_50.scad` | Marker bit patterns (generated from `cv2.aruco` by `build.py`) |
| `layout.json` | Window and marker geometry read back from the `.scad`. `tests/test_refpatch.py` checks that it matches `refpatch.LAYOUTS`. |
| `build.py` | Rebuilds everything: `python build.py [--slice]` |
| `plate_card85.stl` | Frame for **85.6 × 54–55 mm** cards (credit-card size, e.g. Kamera Express DGC-1) |
| `plate_mini109.stl` | Frame for **109 × 63.5 mm** "mini" cards (Calibrite ColorChecker Gray Balance Mini). **Bed ≥ 205 mm.** |
| `plate_ptfe_tab.stl` + `ptfe_tab.stl` | Frame plus tab for the **PTFE-tape** white reference |
| `plate_tile50.stl` | Frame for a **50 × 50 × 3 mm** tile (PTFE / Spectralon-type sheet) |
| `plate_card4x6.stl` | Frame for **4 × 6 in** cards (portrait). Large (196 × 184 mm) and usually more than you need. |
| `plate_card85_relief_h0.stl` | `card85` with **raised two-colour markers** (holder 0) instead of sticker recesses |
| `clip.stl` | Mount: clip over the tray rim (`rim_t` = 4 mm) |
| `stake.stl` | Mount: soil stake, 120 mm blade |
| `stand_post.stl` + `stand_slider.stl` | Mount: slotted 200 mm post with a sliding carrier, for canopy height that grows with the plants |
| `preview.png` | Rendered preview (above) |

## Print

These are PrusaSlicer 2.9.7 CLI estimates with the project PETG profile (`../case/print_profiles/trellis_petg_prusaslicer.ini`: 0.2 mm layers, 4 perimeters, 25 % gyroid) on a 250 × 210 bed. **Supports are off in every case.** A trimesh check of the exported STLs finds no downward faces steeper than 45° above the bed: the lips are 45° chamfers, and the side-printed mounts use teardrop holes.

| Part | Orientation (as exported) | Time | Filament |
|---|---|---|---|
| `plate_card85` | Face up | 2 h 48 min | 35.8 g |
| `plate_ptfe_tab` | Face up | 3 h 16 min | 41.6 g |
| `ptfe_tab` | Flat (white filament preferred) | 33 min | 6.8 g |
| `plate_mini109` | Face up | 3 h 30 min | 44.9 g |
| `plate_tile50` | Face up | 2 h 58 min | 37.5 g |
| `plate_card4x6` | Face up | 5 h 56 min | 78.6 g |
| `clip` | On its side (profile on the bed) | 43 min | 5.3 g |
| `stake` | On its side | 1 h 41 min | 20.2 g |
| `stand_post` | Flat | 1 h 10 min | 13.3 g |
| `stand_slider` | On its side | 1 h 7 min | 10.1 g |

**Typical sets:**

| Set | Parts | Time | Filament |
|---|---|---|---|
| `card85` + clip | plate + clip | ~3.5 h | 41 g |
| PTFE + stand | plate + tab + post + slider | ~6 h | 72 g |
| `mini109` + stand | plate + post + slider | ~6 h | 68 g |

The times use PrusaSlicer's generic machine limits. Fast printers are quicker, as for the case (`../case/PRINTING.md`).

**Material:**
- **Opaque matte black or dark grey PETG**, the same as the case.
- **Black matters.** The frame mustn't reflect coloured light onto the card, and the ArUco markers need contrast against the white sticker margin.
- **Tab:** print `ptfe_tab` in **white or light** filament, so that thin spots in the tape don't darken the reference.

**Two-colour relief markers (`markers = "relief"`):**
- Insert a filament change (M600 / "Color change" in PrusaSlicer) at the plate's top height. For `card85` that's **6.0 mm** (`plate_mm` in `layout.json`). Then print the last 0.6 mm in **white**.
- `holder_index` selects the marker IDs (0–4), so several holders in one frame stay distinct.
- Stickers are easier and work on any single-colour printer.

## Hardware (M3, from the project's stock)

| Qty | Part | Where |
|---|---|---|
| 2 | M3 × 6 screw (pan or cap head) | **Card keepers**: screwed up from below into the Ø2.8 pilot holes in the front strip, self-tapping into PETG. The shanks stand up in front of the card's edge. |
| 2 | M3 × 12 screw + 2 M3 nuts | Plate tongue to the mount pad (any mount). Nuts go under the pad. |
| 1–2 | M3 × 16 screw + nut | Stand only: clamps the slider through the post slot (two holes; one is enough). |
| 2 | Printed stickers, 40 mm (from `markers.pdf`) | Recesses on the plate's wings |

## Assembly

1. **Stickers.**
   - Print [`markers.pdf`](../../docs/calibration/grey_reference/markers.pdf) at **100 %** and check the 100 mm ruler.
   - Cut out the **LEFT** and **RIGHT** stickers for your insert type and holder number. Say `85 x 55 card: LEFT/RIGHT, holder 0` (ids 0 and 1), or `PTFE tab` (ids 6 and 7).
   - Glue them into the recesses with the small **triangle towards the tongue** (the back).
   - Cover them with matte clear tape, or use matte laminated label paper: paper soaks up humidity.
   - The marker ID tells the camera which insert it is. **The wrong pair means a wrong window position.**
2. **Card.**
   - Slide the card in from the open **front** edge, under the side lips, until it touches the back lip.
   - Screw the two M3 × 6 keepers up through the front strip from below.
   - To change the card, back the keepers out 2 mm.
3. **Mount.**
   - Put the plate's tongue on the mount pad and fit 2 × M3 × 12 with nuts underneath.
   - **Clip:** measure your tray rim and set `rim_t` (default 4.0 mm, `rim_h` 14 mm). The plate cantilevers **outwards**, away from the plants.
   - **Stake:** push it into a spare cell or a pot next to the tray.
   - **Stand:**
     - Push the post's point into soil, or cable-tie the post to the tray wall through the two slots near the bottom.
     - Slide the slider over the post and clamp it with M3 × 16 + nut through the slot.
     - **Raise it weekly** to canopy height.
4. **Drainage.**
   - The plate is tilted **5°** (`tilt`), front edge up. Water on the card runs to the back lip and out through the two **drain notches**.
   - The floor under the card is open, so water can't pool under it either.
   - If `refpatch` reports glare, re-export the mount with `tilt = 12–15`.

### Wrapping the PTFE tab

1. Use plain **white** PTFE thread-seal tape (12 mm). The yellow gas and pink tapes are not suitable.
2. Wind it round the tab's **short** side, overlapping each turn by **half** the tape width, from one end to the other and back.
3. Repeat until each face has **≥ 8 layers**, about 4 passes. Pull the tape just taut. Don't stretch it thin.
4. **Opacity check:** lay the wrapped tab on the black printed area of the marker sheet. You must not see the black through it. If you do, add layers.
5. Smooth it flat with a clean fingertip *through a sheet of paper*, so no skin oil gets on the face.
6. Slide it into `plate_ptfe_tab`. The pocket is 3.2 mm thick, for 1.2 mm tab + ~1.6 mm tape. Measure yours; if it's too tight, set `ptfe_t` in the `.scad`.

**Re-wrap** at the start of each experiment, and whenever the tape is dirty or discoloured.

## Parameters (`holder.scad`)

| Parameter | Default | Meaning |
|---|---|---|
| `part` | `plate` | `plate`, `tab`, `clip`, `stake`, `post`, `slider`, `preview`, `assembly` |
| `insert` | `card85` | `card85` (85.6 × 55 × 0.8), `tile50` (50 × 50 × 3), `card4x6` (101.6 × 152.4 × 1), `ptfe_tab`, `mini109` (109 × 63.5 × 2), `custom` (`custom_w/h/t`). **Measure your card's thickness.** |
| `markers` | `sticker` | `sticker` (0.4 mm recess), `relief` (raised white, two-colour), `none` |
| `holder_index` | 0 | Relief marker IDs: `10 * index + 2 * type + side` |
| `tilt` | 5° | Front-up tilt of the mount pad (drainage, glare) |
| `rim_t`, `rim_h` | 4.0, 14 mm | Clip: rim thickness straddled, reach |
| `stake_len` | 120 mm | Stake blade |
| `post_len`, `slider_h` | 200, 32 mm | Stand post length and slider channel height |

The plate geometry (`clr`, `lip`, `frame`, `front`, `wing`, `marker`) is mirrored in `refpatch.LAYOUTS`. **If you change it, update `LAYOUTS`.** `python build.py` rewrites `layout.json`, and the test fails until both agree.

## Design notes

- **Window.**
  - The card is visible over its full width minus 2 mm per side, and from its front edge to 2 mm short of the back.
  - The 2.8 mm lip casts at most a ~3 mm shadow in low side light.
  - `refpatch` measures only the inner 76 % of the window (12 % inset per side).
- **Marker placement.**
  - The markers are 30 mm (5 mm modules) on 40 mm white stickers. That's a 5 mm quiet zone, ≥ 6.5 px per module on the 1280 px live view in the worst planned setup (CM3 Wide at 40 cm, image corner).
  - One marker is enough for detection. Two give a better fit and a consistency check.
- **Wings.** The 44 mm wings put the markers outside the card, so a leaf over a marker doesn't hide the card, and the other way round.
- **Assumptions (unverified).** The 5° tilt and the drainage are **unverified on a real print in a humid room**. So is the self-tapping keeper in a 2 mm floor. Use M3 × 8 + a nut on top if it strips.
