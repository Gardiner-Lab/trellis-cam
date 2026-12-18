# Trellis Cam assembly video: storyboard

**What it covers:** Pi 5 and Camera Module 3 Wide in the case as printed for the prototype: `style="bio"`, `cam_variant="wide"`, `cable="fold"`, `cable_len=200`, `usb_a_cutout=true`, `branding_face="side"`, back GoPro mount with `mount_hole_h = 13`. Deliverables: `hardware/case/body_wide_fold200_usb_bio.stl` and `lid_wide_fold200_usb_bio.stl`.

**Length:** 3 min 20 s at 30 fps. Each scene is an animation followed by a hold, so the caption can be read.

**Sources:**
* `hardware/case/README.md`: the *Long-cable variant → Assembly* steps 1–9, *Assembly*, the hardware list and the warnings.
* `hardware/case/PRINTING.md`, section 5: inserts and iron temperatures.
* `docs/BUILD.md`, sections 3 and 11.
* `hardware/case/README.md`: *Bio-inspired style* (shell, leaf vents, root ribs, USB-A opening, label space) and *Mount tightening*.
* `hardware/label/README.md`, *Bio-inspired case*: the 58 × 15 mm strip on the lid top and the 50 × 85 mm hang tag.
* `docs/prototype/TEST_PLAN.md`: the check IDs shown in the top-right badge.

`make_video.py` holds this table as `SCENES` (captions, timing, camera and icons). `assembly_anim.scad` holds the motion. If you change one of the three, keep the others in step.

**Camera** = OpenSCAD gimbal camera `[target x,y,z, rx, ry, rz, distance]`, eased from A to B over the animation. The visible height is about 0.4 × distance.
* `rz`: 0 = from the GPIO side (−Y, lens on the right), 90 = from the front, 270 = from behind.
* `rx`: below 90 looks down on the case, above 90 looks up from underneath.

**Icons** (yellow triangles, labelled):

| Icon | Label | Meaning |
|---|---|---|
| ESD | ESD | Hold the boards by their edges; touch earth first. |
| Hot iron | HOT 220/230 °C | Iron temperature for that insert. |
| Crease | NO CREASE | Never crease the ribbon. |
| Contacts | CONTACTS | Check which way the cable contacts face. |
| Torque | SNUG ONLY | Don't overtighten (thumb screw: finger-tight + ¼ turn, no pliers). |
| Power | POWER OFF | Connect or disconnect only with the power off. |

| # | Title | Parts needed | Action (animation) | Camera | On-screen caption (≤ 2 lines) | Icons | Check | Time (anim + hold) |
|---|---|---|---|---|---|---|---|---|
| 0 | **Title card** | – | Logo, title, icon legend | – | "Pi 5 + Camera Module 3 Wide, bio case, 200 mm Z-fold cable, USB-stick opening" | legend | – | 5 s |
| 1 | **Parts** | everything | Exploded kit. Every part flies in along its own assembly axis: bio lid up, Pi in front of its standoffs, heatsink, camera behind the body, inserts at their holes, screws further out, microSD under the slot, GoPro buckle and thumb screw behind the back fingers, USB stick over its lid-top opening, strip label and hang tag beside the case, the 200 mm ribbon and the 6 mm former on the side. A *You need* panel lists the parts. | 3/4 view from the GPIO side, slow orbit | "Printed bio body + lid (wide, fold-200, USB), Pi 5, Camera Module 3 Wide, 200 mm cable, / 11 inserts, screws, heatsink, RTC cell, USB stick, GoPro buckle, strip label + hang tag" | – | INC-01 | 8 + 3 |
| 2 | **Heat-set inserts: camera bosses** | body, 4 × M2 × 4 insert, iron | Body front face down, as printed, bosses up. The inserts drop onto the holes. The iron visits each one: presses it in to flush, then lifts off. | From above, orbit | "4 × M2 inserts into the camera bosses (body, front wall). / Iron ~220 °C for these thin bosses; straight, light pressure, stop flush." | hot 220 °C | FIT-02 | 6 + 3 |
| 3 | **Heat-set inserts: Pi standoffs** | lid, 4 × M2.5 × 5.7 insert | Lid lying on its back wall, standoffs up; same press sequence. | From above | "4 × M2.5 inserts into the Pi standoffs on the lid's back wall. Iron ~230 °C. / Lid on its back, propped clear of the mount fingers, standoffs pointing up." | hot 230 °C | FIT-02 | 6 + 2 |
| 4 | **Heat-set inserts: lid screw blocks** | lid, 3 × M3 × 5.7 insert | Lid on its top (as printed), blocks up; same press sequence. | From above | "3 × M3 inserts into the lid blocks (front GPIO side, mid + back USB-C side), ~230 °C. / Only 3: the 4th corner is next to the Wi-Fi antenna." | hot 230 °C | FIT-02 | 5 + 2 |
| 5 | **Window (optional)** | Ø15 × 1 mm disc, clear silicone | The disc moves into the front pocket (red arrow). | Front 3/4 | "Optional: glue the Ø15 × 1 mm window into the front pocket / with a thin bead of clear silicone. Let it cure before the camera goes in." | – | – | 4 + 2 |
| 6 | **Heatsink on the SoC** | Pi 5, heatsink | The heatsink comes in along −X onto the SoC. | Front 3/4 of the board | "Stick the heatsink (max 10 mm tall) on the SoC, the big metal-lidded chip. / Hold boards by the edges; touch earth first." | ESD | FIT-13 | 4 + 3 |
| 7 | **200 mm cable into the Pi 5** | 200 mm cable (22-pin end) | The ribbon slides into the Ethernet-side CAM/DISP connector. The black flap is drawn on the Ethernet side; the gold contacts are on the bottom face, away from the flap, and a gold arrow points down at them. | Close-up from above | "22-pin end of the 200 mm cable into the CAM/DISP port nearer the Ethernet jack, / gold contacts away from the flap. Close the flap, tug gently." | contacts, power off | FIT-05 | 5 + 4 |
| 8 | **Pi 5 into the lid** | lid (translucent), Pi + heatsink + cable, 4 × M2.5 × 6 | The Pi slides back onto the standoffs; the 4 screws spin in. | Front 3/4 into the open lid | "Pi on the 4 standoffs: components facing you, microSD end to the open / bottom, USB-C to the cutout wall. 4 × M2.5 × 6, snug." | ESD, snug only | FIT-03 | 7 + 3 |
| 9 | **RTC battery (optional)** | RTC cell | The cell moves onto the ring on the USB-C wall; the red lead appears to J5. | 3/4 through the translucent lid | "Peel the pad, stick the cell inside the ring on the USB-C wall, / lead toward the bottom; plug it into J5 "BAT"." | – | FIT-11 | 5 + 3 |
| 10 | **Camera into the body** | camera, 4 × M2 × 5 | The lid with the Pi is held 60 mm above the body. GPIO-side shells cut away. The 15-pin end is pushed up into the camera connector from below (gold contacts toward the PCB). The camera slides in from behind, connector edge down, above the cage fences onto the bosses; 4 screws spin in. | Cutaway from the GPIO side, pulled back to show the whole cable | "Peel the lens film. 15-pin end into the camera, contacts toward its PCB. / Slide it in from behind, connector edge DOWN (cable from below); 4 × M2 × 5, snug." | contacts, snug only | FIT-04 | 9 + 3 |
| 11 | **Test before folding** | microSD, PSU | Hold, with a terminal overlay: `rpicam-hello --list-cameras` → `imx708_wide`, `rpicam-still -o test.jpg`, shutdown. | Same (pulled back), slight orbit | "Power up and run  rpicam-hello --list-cameras  (expect imx708_wide), / then  rpicam-still -o test.jpg.  Power down before touching the cable." | power off | BRG-04 | 3 + 6 |
| 12 | **Fold the 200 mm cable into a Z** | 6 mm round former | The loose cable morphs into the Z. Working from the camera: run 3 down, bottom fold over the former (a wooden dowel), run 2 up, top fold over the former, run 1 down to the bend out of the Pi. The former goes to the bottom fold first, then the top fold, then slides out. Lid still 60 mm up: the top fold rides up with it, so the bottom fold rides 30 mm higher. | Cutaway, side 3/4, pulled back | "Work from the camera: down, bottom fold near the floor over a ~6 mm round former, / up, top fold, down to the Pi. Never pinch or crease a fold." | no crease | FIT-05 | 10 + 3 |
| 13 | **Lower the lid** | – | The lid lowers 60 → 0 mm. The geometry is exact: the bottom fold under the camera rolls down by half the lid travel. | Cutaway, pulled back, then moves in | "Lower the lid slowly and straight; the bottom fold rolls down. / If anything resists: stop, lift, re-dress the folds. Never force it." | no crease | FIT-06 | 7 + 3 |
| 14 | **Re-test, lid resting on** | torch | A torch beam shines up through the leaf-slot floor vents under the bottom fold (below runs 2 and 3, under the camera), with the terminal overlay. | From below | "With the lid resting on, repeat the rpicam test. Shine a torch up through / the floor vents: the bottom fold should look round, not flattened." | power off | FIT-05 | 3 + 5 |
| 15 | **Lid screws** | 3 × M3 × 8 button head | 3 screws come up through the floor and spin in. | From below | "3 × M3 × 8 button-head screws from underneath the floor. / Snug, not tight: they go into heat-set inserts in PETG." | snug only | FIT-06 | 6 + 2 |
| 16 | **microSD card** | flashed microSD | The card rises through the floor slot (red arrow). | From below | "Push the flashed card in through the floor slot until it seats. / To remove it, grip the tail in the scoop with a fingernail." | – | FIT-07 | 4 + 3 |
| 17 | **USB stick** *(new)* | low-profile USB stick (stand-in: 14.3 × 4.9 × 15.9 mm nub, SanDisk Ultra Fit size) | The stick comes down through the 21 × 11 mm lid-top opening into the outer USB 3.0 port (upper port of the blue stack) and stops 13.2 mm proud of the lid top. | 3/4 from above | "Push a low-profile USB stick (e.g. SanDisk Ultra Fit) through the lid-top opening / into the outer USB 3.0 port. It stands ~13 mm proud: pinch it to pull it out." | – | – | 4 + 3 |
| 18 | **Strip label; logo on the side** *(new)* | 58 × 15 mm strip label (blank stand-in) | The strip settles on the lid top, centred across the width, between the opening's flare and the lens edge. The camera then swings to the GPIO side; a green arrow points at the debossed logo (drawn with its green inlay). | Above, then 3/4 from the GPIO side | "58 × 15 mm strip label on the lid top, between the USB opening and the lens edge, / bottom edge toward the lens. The Trellis logo is debossed in the side wall." | – | – | 6 + 4 |
| 19 | **GoPro buckle on the back** | 3-prong buckle, M5 thumb screw + nut | The buckle comes in from behind onto the 2 fingers on the lid's back pad (root ribs visible); the thumb screw slides in along the bolt axis and turns. | Low 3/4 from behind | "Slide the buckle onto the 2 fingers on the back, push the M5 thumb screw through, / tighten finger-tight + ¼ turn, no pliers. Wet sites: vents and USB-C sideways or down." † | snug only | FIT-12, MNT-03 | 7 + 3 |
| 20 | **Hang it lens-down** | post, shelf bar | The case swings 90° about the bolt, lens down, back face up: it hangs plumb under the bolt. A post and shelf bar appear above, then a seedling tray ~33 cm below the lens. The camera pulls back. | 3/4, pull back | "Lens down, centred over the tray: the case hangs plumb under the bolt. / CM3 Wide: ~30-40 cm above the plants. Add a safety tether." | – | MNT-01 | 8 + 3 |
| 21 | **Hang tag on the arm** *(new)* | 50 × 85 mm hang tag (blank stand-in), cable tie | The tag moves in and hangs from a cable tie round the post, through its Ø5 hole. | Side view of the post | "Tie the 50 × 85 mm hang tag to the arm through its Ø5 hole (cable tie or string). / It carries the QR code and setup steps. Keep it off the vents and the lens." | – | – | 5 + 3 |
| 22 | **End card** | – | Logo, last frame in the background, pointers to the docs | – | "Full steps: hardware/case/README.md, docs/BUILD.md; checks: docs/prototype/TEST_PLAN.md" | – | – | 7 s |

† `make_video.py` reads `hardware/case/README.md` when it runs. If the README says "1/4 turn", "¼ turn" or "quarter turn" (it does, in *Mount tightening*), `{TORQUE}` becomes "finger-tight + ¼ turn, no pliers"; otherwise just "finger-tight".

**Chapters** (YouTube needs ≥ 10 s each, so scenes are grouped): Intro · Heat-set inserts · Window, heatsink, ribbon · Pi and RTC battery · Camera and first test · Fold and close · Screws, microSD, USB stick · Label, mount, hang.

**Simplifications** (on purpose, also listed in README.md):
* The ribbon is drawn 0.9 mm thick (the real one is about 0.3 mm). It runs in a single plane at the lens-axis band, and the 22-pin end is drawn as wide as the body (16 mm).
* The Pi's CAM/DISP flap is drawn on the Ethernet side of the connector, so "contacts away from the flap" puts the contacts on the bottom face and the camera connector edge comes out down, as on the prototype build. See the contradiction note in `hardware/case/README.md`, *Contacts and cable orientation*.
* The unfolded "loose" cable is a Bézier curve. Its length is not exactly 200 mm. The Z-fold itself uses the model's real path: `fold_zb`, `fold_zt`, `x_run1..3` and `cable_r`.
* Steps the README does in a different order:
  * Step 2 of the long-cable variant (checking the cable flat on the table) is only in the caption of scene 7.
  * The Pi is shown being cabled before it goes into the lid (BUILD.md §3.5 order).
* The heatsink is a generic 8 mm finned block inside the 10 mm envelope.
* The USB stick, strip label and hang tag are plain stand-ins: a 14.3 × 4.9 × 15.9 mm nub on a short plug, a blank 58 × 15 × 0.25 mm strip (grey bars and a QR-sized square), and a blank 50 × 85 mm card. No label text is drawn, so nothing from a real label (network names, passwords) can end up in the video.
* The post, shelf bar and cable tie in scenes 20–21 are schematic.
