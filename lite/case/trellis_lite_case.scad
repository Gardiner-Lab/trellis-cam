// =====================================================================
//  Trellis-CAM Lite -- parametric 3D-printable case, bio-inspired style
//  AI-Thinker ESP32-CAM (OV2640) stacked on an ESP32-CAM-MB USB shield.
//  Same family as hardware/case/ (Pi 5): GoPro fingers (3.0 / 3.2 / R7.5 /
//  M5), ruthex M3 x 5.7 inserts, A2 screws, PETG, bio leaf vents/veins.
//  OpenSCAD 2021.01+.  Units: mm.
// ---------------------------------------------------------------------
//  THREE PRINTED PIECES, ALL JOINTS SCREWED (rev. 2, after a print test)
//   The first version had a push-in hood, an SD door, a flash-LED plug and
//   a hooked cap.  On a real printer the hood and the plug did not fit and
//   the door was loose: friction fits depend on the printer's tolerance.
//   This version has no snap, press or friction fit and no small loose
//   part.  Every joint is an M3 screw into a ruthex heat-set insert, and
//   every sliding clearance is >= 0.35 mm per side (boards 0.5 mm).
//
//  ARCHITECTURE
//   * The lens looks DOWN.  The OV2640 lens is perpendicular to the
//     ESP32-CAM board, so the board stack lies horizontal: ESP32-CAM
//     (camera side down) at the bottom, the MB shield above it (its
//     component side down, plugged onto the CAM's pins).
//   * "body" = an upturned cup (top + four walls, open bottom).  It holds
//     the stack laterally (walls), stops the MB from above (edge ledges and
//     a cross rib), and carries the USB opening, the OPEN microSD slot under
//     a drip brow, the IO0/RST pin holes, the cable clip, the side vents and
//     the two top bosses for the stem.  Four shoulder lobes (one per corner)
//     carry the cap inserts A1-A4.  Prints UPRIGHT (open bottom on the bed):
//     no supports, one ~25 mm internal bridge (the ceiling).
//   * "cap"  = the floor / lens face, with the anti-glare HOOD SUNK INTO IT:
//     the lens sits at the top of a field-of-view cone in a thick lens boss,
//     7.5 mm above the flat cap face (the old push-in hood reached the same
//     depth).  It also carries the camera seat + square clip, the three posts
//     that lift the ESP32-CAM board, a closed baffle box round the flash LED
//     (no hole: the LED is blocked by solid plastic) and the leaflet
//     intake/drain vents.  Held by 4 x M3 into A1-A4.  Remove it to focus
//     the lens.  Prints face down, flat, no supports or bridges.
//   * "stem" = leaf-shaped saddle with the GoPro fingers, 2 x M3 into the
//     body's top bosses (B1, B2).  Printed on its end so every finger layer
//     runs root to tip (as the Pi lid's back fingers).  The case hangs plumb
//     under the bolt.
//
//  Coordinates (in use): X along the boards, 0 = the ESP32-CAM's SD/pin
//  end edge, + toward the antenna / USB end.  Y across, 0 = the CAM's
//  IO0-side long edge (the 5V/GND pin row).  Z up, 0 = cap bottom face.
//  Seen from BELOW (from the plants) with +X up the page, +Y is to the
//  right: the same view as the usual ESP32-CAM front pinout drawing.
// =====================================================================

/* [Output] */
part = "assembly";      // [assembly, exploded, section, body, cap, stem]
print_orient = true;    // single parts: turn into print orientation
explode = 0;            // assembly: spread the parts by this much (exploded uses 18 if 0)
cutaway = false;        // assembly: cut at the lens plane (Y = lens Y) to see inside
xray = false;           // assembly: translucent shells
show_keepout = true;    // assembly: show the PCB-antenna keep-out zone
body_stl = "";          // section/previews: import this body STL (print orientation) instead of the slow CGAL body

/* [ESP32-CAM (AI-Thinker)] */
// [D] = AI-Thinker drawing, [S] = seller data (Tinytronics SKU 002132 / 004470), [P] = scaled from a
// top-view photo, [A] = assumed -- measure!
// [S] ESP32-CAM: "40x27x12mm (including headers, without camera)" -> checked below (cam_overall)
cam_l = 40.5;           // [D][S] 40 (drawing, Tinytronics) .. 40.5 (datasheet text); 40.5 = safe
cam_w = 27.0;           // [D][S]
cam_t = 1.0;            // [A] PCB thickness
ant_l = 6.3;            // [D] PCB-antenna zone at the +X end (back side)
pin_x0 = 4.35;          // [D] first header pin from the SD end edge
pin_y = 2.07;           // [D] pin rows 2.07 mm in from the long edges (22.86 apart)
pin_n = 8;  pin_p = 2.54;  // [D]
tail_front = 2.5;       // [A] header pin tails below the camera-side face
male_spacer = 2.5;      // [A] plastic spacer of the CAM's male headers (back side)
male_pin = 6.0;         // [A] male pin length above the spacer (goes into the MB's female header)
sd_h = 1.85;            // [A] microSD socket height on the camera side
sd_y = [6.6, 20.9];     // [P] socket across Y (card mouth at the X = 0 edge)
sd_x1 = 16;             // [P] socket length from the SD end edge
card_w = 11;            // microSD card width (spec)
lens_xy = [10.4, 13.5]; // [P] lens axis, from the SD end edge / IO0 edge
holder = 8.5;           // [A] square lens holder
holder_h = 3.6;         // [A] holder height (sensor/FPC back -> barrel base)
mod_h = 6.0;            // [A] module height FPC back -> lens tip
lens_d = 7.5;           // [A] lens barrel / focus ring diameter
tape = 0.4;             // [A] foam tape module -> SD socket (compresses)
pupil_r = 1.2;          // [A] lens entrance radius at the tip
lens_fov = 78;          // diagonal FOV for the hood (standard OV2640 lens ~66-78)
fpc_conn = [24, 28, 5.2, 21.8];   // [P] camera FPC connector [x0, x1, y0, y1]
flash_xy = [31.8, 24.8];// [P] white flash LED (GPIO4, also SD DATA1)
flash_sz = 3.0;         // [P]

/* [ESP32-CAM-MB shield] */
mb_x0 = 2.8;            // [A] MB edge at the header end (headers flush with it)
mb_l = 40.0;            // [S] 40 x 27 (MB sticks out past the CAM at the USB end)
mb_w = 27.0;            // [S]
mb_t = 1.6;             // [A]
hdr_h = 8.5;            // [A] female header height
mb_tail = 1.5;          // [A] header solder tails above the MB back
usb_protr = 0.6;        // [A] micro-USB receptacle past the MB end
usb_hw = [7.6, 2.8];    // micro-USB receptacle [w, h] (spec ~7.5 x 2.5..3)
btn_from_end = 7.0;     // [P] IO0 / RST side-push buttons: centre from the USB end
btn_protr = 1.0;        // [P] button body past the MB long edge
btn_h = 3.5;            // [A] button body below the MB component face

/* [Lens and sunk hood] */
hood_d = 7.5;           // cap face (= hood mouth) -> lens tip.  The hood is a cone in the cap, not a part.
cam_preload = 0.2;      // board posts push the module 0.2 into its foam tape

/* [Shell & fit] */
wall = 2.4;             // side walls (>= 2.0 left under the top roll)
top_t = 2.2;            // top
cap_t = 2.0;            // cap plate
clr = 0.5;              // board -> wall clearance per side (the stack slides in)
tol = 0.4;              // cap lip -> body clearance per side
clip_clr = 0.35;        // camera holder -> square clip clearance per side (drop-in, not a press fit)
lip_h = 2.0;  lip_t = 1.2;
pod_r = 3.0;            // outer vertical corner radius
roll_k = 1.6;  roll_d = 4.0;   // top-edge roll: inset at the top, height
fil = 3.0;              // fillet between the shoulders and the walls
mb_gap = 0.5;           // MB back -> stop ledges (gravity holds the stack on the posts)

/* [Mount] */
prong_t = 3.0;  prong_gap = 3.2;  prong_r = 7.5;   // GoPro std, as hardware/case
mount_hole_d = 5.2;  mount_hole_h = 13;            // as hardware/case (FEA-chosen)
mount_prongs = 2;
prong_end_fillet = 2;  prong_fillet = 1.2;
bolt_x = 20;            // bolt over the centre of mass
boss_h = 5.3;           // stem bosses above the top
boss_or = 4.2;          // stem boss radius
plate_t = 4.5;  socket_d = 1.5;
socket_clr = 0.4;       // stem socket over the boss, per side
st_collar_t = 3.0;      // stem: petiole collar = the print foot (stem prints on end, fingers root -> tip)
st_collar_w = 30;       //   collar width across (Y)
st_collar_up = 3.0;     //   collar top above the plate top (= the finger gusset height there)

/* [Access] */
cable_d = 3.6;          // USB cable diameter for the clip (3..4.5)
pin_hole_d = 1.8;       // IO0 / MB-RST pin holes
// ESP32-CAM's OWN reset button (the one that works; the MB's RST is dead on Tinytronics shields).
// EVERYDAY USE: many ESP32-CAM boards don't start at power-up until RST is pressed (EN rises before
// 3.3 V is stable), so this hole is pressed after every plug-in: it is labelled and drip-browed.
// It is a top-push switch on the BACK of the ESP32-CAM (the side facing the MB), sandwiched between
// the boards.  A straight paper clip reaches it through an angled channel that enters a wall past the
// end of the header row and runs down, diagonally and under the MB, onto the button top.
// Position: the user found it on the real board "right by the 5V pin" = next to the last pin of the
// 5V/GND row (the Y = pin_y row, IO0 side), at the end of that row toward the USB/antenna end, just
// inboard of it.  The exact centre is NOT in any datasheet: measure it (README "Please measure"
// item 5) and set cam_rst_pos.  The fit-test coupon (piece 3) has the channel to check it.
cam_rst_pos = [pin_x0 + (pin_n - 1)*pin_p, pin_y + 3.7];  // [user, real board; centre A] = [22.1, 5.8]: [x from the SD-end edge, y from the IO0 edge]
cam_rst_h = 1.5;        // [A] button top above the CAM back face
cam_rst_wall = "io0";   // wall the channel enters: "io0", "rst" (long walls) or "sd" (SD-end wall)
rst_entry = 28.5;       // where the channel axis leaves the inner face of that wall: x for io0/rst, y for sd
rst_a = 35;             // channel descent below horizontal (steeper presses harder, shallower clears the MB)
rst_hole_d = 1.8;       // channel diameter (paper clip / SIM tool, as the IO0 hole)
rst_label = true;       // debossed "RST" next to the hole (it is pressed after every power-up)
rst_label_h = 2.6;      // letter height
sd_flare = 1.0;         // SD slot: 45 deg flare round the outer edge (fingernail / pen tip access)

/* [Branding] */
branding = true;
branding_logo_h = 22;   // the shared logo is drawn for >= 28; below it is cleaned up for a 0.4 nozzle (see logo2d_* below)
branding_depth = 0.6;   // deboss depth (3 layers at 0.2)
logo_gap_min = 0.5;     // min plastic between deboss grooves (the 22 mm logo's gaps are 0.47 -> thinned 0.02/side)

/* [Hidden] */
use <../../hardware/case/branding/branding.scad>
use <../../hardware/case/bio/bio_patterns.scad>
$fn = 48;
eps = 0.01;

// ---- fasteners (fastener standard of hardware/case/README.md) ----
m3_insert_d = 4.0;  m3_insert_depth = 6.7;   // ruthex RX-M3x5.7
m3_insert_len = 5.7;
m3_clear_d = 3.6;       // generous: the screws only have to pass
screw_cap_l = 8;        // A: M3 x 8 button head, cap -> shoulders (4x)
screw_stem_l = 8;       // B: M3 x 8 button head, stem -> top bosses (2x)
ant_keep = 5;           // no metal closer than this to the PCB antenna

// =====================================================================
//  DERIVED LAYOUT
// =====================================================================
barrel = mod_h - holder_h;
z_tip = hood_d;                              // lens tip
z_seat = z_tip + barrel;                     // holder base rests here (top of the lens boss)
z_pf = z_seat + holder_h + tape + sd_h - cam_preload;   // CAM camera-side face (post tops)
z_pb = z_pf + cam_t;                         // CAM back face
z_mbf = z_pb + male_spacer + hdr_h;          // MB component face (faces down)
z_mbb = z_mbf + mb_t;                        // MB back face
z_ceil = z_mbb + mb_tail + 0.45;
H = z_ceil + top_t;

mb_x1 = mb_x0 + mb_l;
cav = [-clr, -clr, mb_x1 + usb_protr + 0.4, cam_w + clr];   // [x0, y0, x1, y1]
ox0 = cav[0] - wall;  oy0 = cav[1] - wall;  ox1 = cav[2] + wall;  oy1 = cav[3] + wall;
yc = cam_w/2;

// four shoulder lobes (cap inserts A1..A4), each >= 1.8 mm clear of the cavity corner
sh_r = m3_insert_d/2 + 1.8;
sh_dx = 3.4;  sh_dy = 1.8;
shoulders = [[cav[0] - sh_dx, cav[1] - sh_dy], [cav[0] - sh_dx, cav[3] + sh_dy],     // A1 SD/IO0, A2 SD/logo
             [cav[2] + sh_dx, cav[1] - sh_dy], [cav[2] + sh_dx, cav[3] + sh_dy]];    // A3 USB/IO0, A4 USB/logo

btn_x = mb_x1 - btn_from_end;
z_btn = z_mbf - btn_h/2;
usb_z = z_mbf - usb_hw[1]/2;
sd_c = [ (sd_y[0] + sd_y[1])/2, z_pf - sd_h/2 ];   // [y, z] of the card mouth
sd_open = [card_w + 3, 4.5];
usb_open = [12.5, 8.5];

boss_r = 9.5;                                // cap lens boss
collar_h = min(2.0, holder_h - 1.0);  collar_w = 1.2;
clip_in = holder + 2*clip_clr;               // square clip opening
posts = [[0.2, 0.2, 2.8, 2.8], [0.2, cam_w - 2.8, 2.8, cam_w - 0.2],
         [cam_l - 3.5, 3.0, cam_l - 0.3, cam_w - 3.0]];     // [x0, y0, x1, y1], tops at z_pf
cup_in = 4.6;  cup_w = 1.2;                  // flash-LED baffle box (inside, wall)
cup_top = z_pf - 0.9;

// stem
stem_x = bolt_x - 8.05;                      // plate centre (finger root strip centre)
stem_bosses = [[stem_x, yc - 10], [stem_x, yc + 10]];
z_plb = H + boss_h - socket_d;               // plate bottom
z_plt = z_plb + plate_t;                     // plate top = finger base
z_bolt = z_plt + mount_hole_h;
st_collar_z0 = H + 0.4;                      // collar bottom: 0.4 above the body top

// sunk hood / field of view: cone from the cap face up to the lens bore
cone_a = lens_fov/2 + 5;
function fov_r(z) = pupil_r + (z_tip - z)*tan(cone_a) + 0.3;
bore_r = lens_d/2 + 0.3;                     // lens barrel bore
z_join = z_tip - (bore_r - pupil_r - 0.3)/tan(cone_a);   // cone meets the bore here
hood_rin_mouth = fov_r(0);
hood_rin_top = bore_r;

// CAM RST channel: straight axis from the button top outward and up through cam_rst_wall
rst_T = [cam_rst_pos[0], cam_rst_pos[1], z_pb + cam_rst_h];          // button top (paper-clip tip)
rst_E = cam_rst_wall == "io0" ? [rst_entry, cav[1]] : cam_rst_wall == "rst" ? [rst_entry, cav[3]] : [cav[0], rst_entry];   // inner face
rst_n = cam_rst_wall == "io0" ? [0, 1] : cam_rst_wall == "rst" ? [0, -1] : [1, 0];   // inward wall normal
rst_h = [rst_T[0] - rst_E[0], rst_T[1] - rst_E[1]];                 // horizontal, wall -> button
rst_L = norm(rst_h);  rst_uh = rst_h / rst_L;
rst_Lw = wall / (rst_uh * rst_n);                                    // horizontal run through the wall
function rst_at(d) = [rst_T[0] - d*rst_uh[0], rst_T[1] - d*rst_uh[1], rst_T[2] + d*tan(rst_a)];   // axis point d (horizontal) out from the button
rst_in = rst_at(rst_L);              // axis leaves the inner wall face
rst_out = rst_at(rst_L + rst_Lw);    // ... and the outer face (the hole you put the paper clip in)
rst_v = [-rst_uh[0]*cos(rst_a), -rst_uh[1]*cos(rst_a), sin(rst_a)];  // unit axis, outward and up
rst_len = (rst_L + rst_Lw)/cos(rst_a);                               // paper clip from the outer face to the button
// header rows (male spacer + MB female header, full height between the boards) as [x0, y0, x1, y1]
hdr_boxes = [for (y = [pin_y, cam_w - pin_y]) [pin_x0 - 1.27, y - 1.27, pin_x0 + (pin_n - 0.5)*pin_p, y + 1.27]];
rst_clip_hdr = min([for (k = [0:40]) let(p = rst_at(rst_L*k/40)) for (b = hdr_boxes) rdist([p[0], p[1]], b)]);   // clip axis -> headers
rst_clip_mb = max([for (k = [0:40]) let(p = rst_at(rst_L*k/40)) if (p[0] >= mb_x0 && p[0] <= mb_x1) p[2]]);       // highest clip point under the MB
rst_wall_x = [min(rst_in[0], rst_out[0]) - rst_hole_d/2, max(rst_in[0], rst_out[0]) + rst_hole_d/2];           // channel's x span in the wall
rst_label_c = [rst_out[0] - 3.3, rst_out[2] - rst_hole_d/2 - 1.2 - rst_label_h/2];   // label centre [along the wall, z]: under the hole
rst_label_w = 2.25*rst_label_h;                                                          // approx. width of "RST" (bold)
rst_zone_x0 = min(rst_wall_x[0], rst_label_c[0] - rst_label_w/2) - 1.5;                 // vents / grooves stop here

// antenna zone (back side of the CAM, +X end)
ant_box = [cam_l - ant_l, 0, z_pb - 1.0, cam_l, cam_w, z_pb + 1.5];

// outer size (for the docs)
outer_l = max(ox1, shoulders[2][0] + sh_r) - (shoulders[0][0] - sh_r);
outer_w = (shoulders[1][1] + sh_r) - (shoulders[0][1] - sh_r);

// =====================================================================
//  CHECKS
// =====================================================================
function box_dist(p, b) = let(
    dx = max(b[0] - p[0], 0, p[0] - b[3]), dy = max(b[1] - p[1], 0, p[1] - b[4]),
    dz = max(b[2] - p[2], 0, p[2] - b[5])) sqrt(dx*dx + dy*dy + dz*dz);
// metal we add: inserts + screws (vertical spans, ends listed) and the M5 bolt
metal = concat(
    [for (s = shoulders) for (z = [0, cap_t + m3_insert_depth]) [s[0], s[1], z]],
    [for (s = stem_bosses) for (z = [H + boss_h - m3_insert_depth, z_plt + 2]) [s[0], s[1], z]],
    [for (y = [yc - 15, yc + 15]) [bolt_x, y, z_bolt]]);
ant_min = min([for (p = metal) box_dist(p, ant_box)]);
assert(ant_min >= ant_keep, str("metal within ", ant_min, " mm of the PCB antenna (min ", ant_keep, ")"));
assert(screw_cap_l - cap_t <= m3_insert_depth - 0.3 && screw_cap_l - cap_t >= 4, "cap screw length vs insert hole");
assert(screw_stem_l - (plate_t - socket_d) <= m3_insert_depth - 0.3 && screw_stem_l - (plate_t - socket_d) >= 4,
       "stem screw length vs insert hole");
assert(H + boss_h - m3_insert_depth >= z_ceil + 0.8, "stem insert hole breaks into the cavity");
assert(sh_r - m3_insert_d/2 >= 1.8 - 1e-6, "< 4 perimeters around the cap inserts");
assert(min([for (s = shoulders) norm([s[0] - (s[0] < cav[0] ? cav[0] : cav[2]), s[1] - (s[1] < 0 ? cav[1] : cav[3])]) - m3_insert_d/2]) >= 1.8 - 1e-6,
       "cap insert too close to the cavity corner");
assert(wall - roll_k*pow(1 - (H - z_ceil)/roll_d, 2) >= 2.0, "top roll leaves < 2 mm of wall at the ceiling");
assert(z_join > cap_t && z_join < z_tip, "hood cone does not meet the lens bore inside the boss");
assert(boss_r - fov_r(cap_t) >= 1.6, "lens boss wall round the hood cone < 1.6 mm");
assert(lens_xy[0] - hood_rin_mouth - ox0 >= 2, "hood mouth too close to the SD-end edge of the cap");
assert(cone_a <= 45, "hood cone overhang > 45 deg from vertical (cap prints face down)");
assert(0.9 < pin_y - 0.85, "MB ledge reaches the header tails");
assert(collar_h >= 1.5, "collar too low to stop tilt");
assert(cup_top < z_pf - 0.6, "flash baffle hits the PCB");
assert(st_collar_z0 > H, "stem collar hits the body top");
assert(logo_dims[1] <= H - roll_d - cap_t, "logo taller than the RST wall's flat band");
assert(branding_depth <= wall - 1.6, "logo deboss leaves < 1.6 mm of wall");
assert(sd_c[1] + sd_open[1]/2 + sd_flare < sd_c[1] + 4.6, "SD slot flare runs into its drip brow");
assert(cam_rst_wall == "sd" || cam_rst_wall == "io0" || cam_rst_wall == "rst", "cam_rst_wall must be sd, io0 or rst");
assert(rst_uh * rst_n > 0.3, "CAM RST channel too oblique to its wall (or the button is on the wrong side)");
assert(rst_clip_hdr >= 0.5 + 0.3, str("CAM RST paper clip axis passes ", rst_clip_hdr, " mm from a header row (min 0.8 = clip radius + 0.3): move rst_entry"));
assert(rst_clip_mb <= z_mbf - 1.0, "CAM RST channel hits the MB: lower rst_a or move rst_entry");
assert(cam_rst_wall == "sd" || rst_wall_x[1] <= btn_x - 2.6 - 0.5 || rst_wall_x[0] >= btn_x + 2.6 + 0.5, "CAM RST hole runs into the MB button slot");   // (its countersink may cut the end of the button node: fine)
assert(rst_out[2] + rst_hole_d/2/cos(rst_a) + 0.8 <= H - roll_d, "CAM RST hole reaches the top roll");
assert(rst_out[2] + rst_hole_d/2 + 0.3 + 1.6 <= H - roll_d + 0.3, "CAM RST drip brow runs into the top roll");
assert(!rst_label || cam_rst_wall == "sd" || rst_label_c[0] + rst_label_w/2 <= btn_x - 4.5 - 0.3, "RST label runs into the IO0 button node");
assert(cam_rst_wall != "sd" || rst_out[2] - rst_hole_d/2/cos(rst_a) - 0.8 >= sd_c[1] + 4.6 + 2*1.8, "CAM RST hole runs into the SD brow");
assert(cam_rst_wall != "rst" || !branding || rst_wall_x[0] >= logo_c[0] + logo_dims[0]/2 + 1, "CAM RST hole runs into the logo");
assert(clr >= 0.4 && tol >= 0.35 && clip_clr >= 0.3 && socket_clr >= 0.3, "a sliding fit is below 0.3-0.4 mm per side");
// [S] Tinytronics: ESP32-CAM 12 mm thick incl. headers (front pin tails -> back pin tips), without camera
cam_overall = tail_front + cam_t + male_spacer + male_pin;
assert(abs(cam_overall - 12) <= 0.5, str("CAM header stack ", cam_overall, " mm disagrees with the seller's 12 mm"));
assert(male_pin <= hdr_h - 0.5, "male pins would bottom out in the MB's female headers");
echo(str("LITE CASE: outer ", outer_l, " x ", outer_w, " x ", H, " mm (flat lens face, hood sunk into the cap; stem/mount ",
         z_bolt + prong_r - H, " above); PCB antenna to nearest added metal ", ant_min, " mm"));
echo(str("LITE CASE: CAM incl. headers ", cam_overall, " mm (seller: 12); z of CAM camera face ", z_pf, ", MB back ", z_mbb, ", ceiling ", z_ceil,
         "; lens tip ", z_tip, "; hood cone mouth r ", hood_rin_mouth, " -> bore r ", bore_r, " at z ", z_join));
echo(str("LITE CASE: CAM RST channel through the ", cam_rst_wall, " wall, ", rst_a, " deg down: outer hole at ", rst_out,
         ", button top ", rst_T, " (", rst_len, " mm of paper clip from the outer face; clip clears the headers by ", rst_clip_hdr - 0.5, " mm)"));
echo(str("LITE CASE: plastic over the antenna: top ", top_t, " mm (", z_ceil - ant_box[5], " mm air), walls ", wall, " mm"));

// =====================================================================
//  HELPERS
// =====================================================================
module rrect(x0, y0, x1, y1, r) hull() for (x = [x0 + r, x1 - r], y = [y0 + r, y1 - r]) translate([x, y]) circle(r = r);
function rdist(p, b) = let(dx = max(b[0] - p[0], 0, p[0] - b[2]), dy = max(b[1] - p[1], 0, p[1] - b[3])) sqrt(dx*dx + dy*dy);

// plan outline: rounded box + four corner shoulders, concave corners filleted
module plan2d() offset(r = -fil) offset(r = fil) union() {
    rrect(ox0, oy0, ox1, oy1, pod_r);
    for (s = shoulders) translate(s) circle(r = sh_r, $fn = 40);
}
function roll_in(z) = z > H - roll_d ? roll_k*pow((z - (H - roll_d))/roll_d, 2) : 0;
roll_n = 16;
module shell_solid() {
    translate([0, 0, cap_t]) linear_extrude(H - roll_d - cap_t + eps) plan2d();
    for (k = [0:roll_n - 1]) let(z0 = H - roll_d + k*roll_d/roll_n)
        translate([0, 0, z0]) linear_extrude(roll_d/roll_n + (k < roll_n - 1 ? eps : 0))
            offset(delta = -roll_in(z0 + roll_d/roll_n)) plan2d();
}
// rounded slot through an X-normal wall, centred (y, z)
module x_slot(x0, x1, y, z, w, h, r = 1.2)
    hull() for (dy = [-w/2 + r, w/2 - r], dz = [-h/2 + r, h/2 - r])
        translate([x0, y + dy, z + dz]) rotate([0, 90, 0]) cylinder(r = r, h = x1 - x0, $fn = 20);
// horizontal hole along Z with a teardrop point toward +X (= up when the stem prints on its -X end)
module teardrop_z(d, h) linear_extrude(h) hull() {
    circle(d = d);
    translate([d/2*sqrt(2), 0]) rotate(45) square(eps, center = true);
}

// =====================================================================
//  BIO PATTERNS (data from hardware/case/bio/bio_patterns.scad)
// =====================================================================
// side walls: one large leaf (the Pi case's leaf data), cropped 1:1 in Z
vent_s = (wall + 0.2) * 1.0;     // 45 deg channel rise through the wall
vent_los = 0.5;
leaf_sx = (ox1 - 1) / bio_leaf_ref()[0];
leaf_z0 = 30;
function lv_map(q) = [1 + q[0]*leaf_sx, q[1] - leaf_z0, q[2]];
function lveins() = [for (v = bio_leaf_veins()) [v[0], [for (q = v[1]) lv_map(q)]]];
function rlos(p, q, w) = let(a = atan2(q[1] - p[1], q[0] - p[0])) min(w/2, (vent_s - vent_los)*abs(cos(a))/2);
function inbox(p, r, b) = p[0] - r >= b[0] && p[0] + r <= b[2] && p[1] - r >= b[1] && p[1] + r <= b[3];
function vopen(p, r, zones) = len([for (b = zones) if (inbox(p, r, b)) 1]) > 0;
function vrad(v, k) = let(j = min(k, len(v) - 2)) rlos(v[j], v[j+1], v[k][2]);
function vflags(v, zones) = [for (k = [0:len(v) - 1]) vopen(v[k], vrad(v, k), zones)];
function vdist(o, k) = min(concat([k + 1, len(o) - k], [for (j = [0:len(o) - 1]) if (!o[j]) abs(j - k)]));
vtaper = 4;
function vr(v, o, k) = vrad(v, k) * min(1, 0.3 + 0.7*(vdist(o, k) - 1)/vtaper);
function vsegs(v, zones) = let(o = vflags(v, zones))
    [for (k = [0:len(v) - 2]) if (o[k] && o[k+1]) [v[k], v[k+1], vr(v, o, k), vr(v, o, k + 1)]];
function lvsegs(zones) = [for (v = lveins()) if (v[0] == 1) each vsegs(v[1], zones)];
function segs_area(g) = let(s = [for (q = g) norm([q[1][0] - q[0][0], q[1][1] - q[0][1]]) * (q[2] + q[3])])
    len(s) ? [for (a = s) 1] * s : 0;
module seg2d(p, q, rp, rq) hull() {
    translate([p[0], p[1]]) circle(r = rp, $fn = 10);
    translate([q[0], q[1]]) circle(r = rq, $fn = 10);
}
// vent zone on the IO0 (Y-) wall [x0, z0, x1, z1]: from just above the cap lip up to the MB
// (inner end of every channel stays under the MB ledges and clear of the IO0 slot)
vzones = [[2, cap_t + lip_h + 1.0, cam_rst_wall == "io0" ? min(btn_x - 5.5, rst_zone_x0) : btn_x - 5.5, z_mbb + mb_gap - 0.1 - vent_s]];   // (stops short of the CAM RST channel)
vsegs_l = lvsegs(vzones);
logo_dims = trellis_badge_dims(branding_logo_h, 6, "row", false);
logo_c = [15, (cap_t + H - roll_d)/2];        // [x, z] on the RST (Y+) wall
module wall_ko2d(right) {
    translate([-30, -10]) square([32, 80]);                           // shoulders
    translate([btn_x - 5.5, -10]) square([11, 80]);                    // button node
    if (right == (cam_rst_wall == "rst") && cam_rst_wall != "sd")      // CAM RST hole
        translate([rst_zone_x0, rst_label_c[1] - rst_label_h]) square([rst_wall_x[1] - rst_zone_x0 + 1, 40]);
    if (right && branding) translate([logo_c[0] - logo_dims[0]/2 - 2, logo_c[1] - logo_dims[1]/2 - 2])
        square([logo_dims[0] + 4, logo_dims[1] + 4]);
}
module grooves2d(right) difference() {
    union() for (v = lveins())
        for (k = [0:len(v[1]) - 2]) let(p = v[1][k], q = v[1][k+1], f = v[0] == 0 ? 0.45 : 0.2)
            seg2d(p, q, p[2]*f, q[2]*f);
    wall_ko2d(right);
    translate([-50, -50]) square([200, 50 + cap_t + 0.6]);              // keep the grooves off the bottom edge
}
// 2D [x, z] pattern -> cutter through the Y- wall (right: mirrored about y = yc), inner end higher by k/mm
module ywall_cut(depth, k, right) {
    yo = oy0;
    module one() multmatrix([[1, 0, 0, 0], [0, 1, 0, 0], [0, k, 1, -k*yo], [0, 0, 0, 1]])
        translate([0, yo + depth, 0]) rotate([90, 0, 0]) linear_extrude(depth + 1.2) children();
    if (right) translate([0, 2*yc, 0]) mirror([0, 1, 0]) one() children();
    else one() children();
}
// cap: the Pi case's floor leaflet tile (straight slots: intake + drains)
cv_off = [-1, -4];        // phase of the leaflet tile (chosen for the most open area)
cap_in = [cav[0] + tol + lip_t + 0.8, cav[1] + tol + lip_t + 0.8, cav[2] - tol - lip_t - 0.8, cav[3] - tol - lip_t - 0.8];
cup_box = [flash_xy[0] - cup_in/2 - cup_w, flash_xy[1] - cup_in/2 - cup_w, flash_xy[0] + cup_in/2 + cup_w, cav[3] - tol];
function cap_free(p, r) = p[0] - r >= cap_in[0] && p[0] + r <= cap_in[2] && p[1] - r >= cap_in[1] && p[1] + r <= cap_in[3]
    && norm([p[0] - lens_xy[0], p[1] - lens_xy[1]]) >= boss_r + 1.2 + r
    && rdist(p, cup_box) >= r + 0.8
    && len([for (b = posts) if (rdist(p, b) < r + 0.8) 1]) == 0;
function cveins() = [for (v = bio_floor_veins()) [for (q = v[1]) [q[0] + cv_off[0], q[1] + cv_off[1], q[2]]]];
function cfok(v, k) = k >= 0 && k < len(v) - 1 && cap_free(v[k], v[k][2]/2) && cap_free(v[k+1], v[k+1][2]/2);
function cfseg(v, k) = cfok(v, k) && (cfok(v, k - 1) || cfok(v, k + 1));
cap_segs = [for (v = cveins()) for (k = [0:len(v) - 2]) if (cfseg(v, k)) [v[k], v[k+1], v[k][2]/2, v[k+1][2]/2]];
echo(str("LITE CASE: vents -- side (IO0 wall, 45 deg leaf channels) ", segs_area(vsegs_l),
         " mm^2, cap leaflets (intake + drain) ", segs_area(cap_segs), " mm^2"));

// =====================================================================
//  BODY
// =====================================================================
node_in = 0.3;           // node ellipsoid centre this far inside the wall face (crosses it at an angle: clean union)
module node(right) {     // outward ridge over a button slot
    s = right ? 1 : -1;  y_out = (right ? oy1 : oy0) - s*node_in;
    hull() {
        translate([btn_x, y_out, cap_t]) scale([4.5, 1.1, 1]) cylinder(r = 1, h = eps, $fn = 32);
        translate([btn_x, y_out, H - roll_d - 2.5]) scale([4.5, 1.1, 2.5]) sphere(r = 1, $fn = 24);
    }
}
module brow(x_out, dir, y, w, z0, s = 1.8, e = 0.2) {   // drip brow on an X-normal end wall (45 deg both faces); e = embed
    translate([x_out, y - w/2, z0]) rotate([90, 0, 0]) mirror([0, 0, 1]) linear_extrude(w)
        polygon([[-dir*e, 0], [dir*s, s], [-dir*e, 2*s]]);
}
module cable_clip() {
    cx = ox1 + 5.5;  ri = cable_d/2 + 0.1;  ro = ri + 1.6;
    translate([0, 0, cap_t]) linear_extrude(8) difference() {
        union() {
            translate([ox1 - 0.6, yc - 1.5]) square([cx - ox1 - ro + 0.6 + 0.5, 3]);
            translate([cx, yc]) circle(r = ro);
        }
        translate([cx, yc]) circle(r = ri);
        translate([cx, yc - cable_d*0.375]) square([ro + 1, cable_d*0.75]);
    }
}
// open microSD slot through the SD-end wall, with a 45 deg flare round its outer edge
module sd_slot() {
    x_slot(ox0 - 2, cav[0] + 0.5, sd_c[0], sd_c[1], sd_open[0], sd_open[1]);
    hull() {
        x_slot(ox0 + sd_flare, ox0 + sd_flare + eps, sd_c[0], sd_c[1], sd_open[0], sd_open[1]);
        x_slot(ox0 - 1, ox0 + eps, sd_c[0], sd_c[1], sd_open[0] + 2*sd_flare, sd_open[1] + 2*sd_flare, 1.2 + sd_flare);
    }
}
// orient +Z along the channel axis (outward and up)
module rst_dir() rotate([0, acos(rst_v[2]), atan2(rst_v[1], rst_v[0])]) children();
// "RST" label (debossed, reads upright with the lens down) and a small drip brow over the hole
module rst_label_cut() if (rst_label && cam_rst_wall != "sd") {
    right = cam_rst_wall == "rst";  yw = right ? oy1 : oy0;
    translate([rst_label_c[0], yw - (right ? 1 : -1)*0.6, rst_label_c[1]]) rotate([90, 0, right ? 180 : 0])   // 0.6 deep, extruded outward
        linear_extrude(0.6 + 1) text("RST", size = rst_label_h, font = "Liberation Sans:style=Bold", halign = "center", valign = "center");
}
module rst_brow() if (cam_rst_wall != "sd") {
    right = cam_rst_wall == "rst";  yw = right ? oy1 : oy0;  sgn = right ? 1 : -1;  w = 6;
    zb = rst_out[2] + rst_hole_d/2 + 0.3;
    translate([rst_out[0] - w/2, yw, zb]) rotate([90, 0, 90]) linear_extrude(w)
        polygon([[-sgn*0.2, 0], [sgn*0.8, 0.8], [-sgn*0.2, 1.6]]);
}
module rst_channel() {
    translate(rst_in) rst_dir() translate([0, 0, -1.5]) cylinder(d = rst_hole_d, h = rst_Lw/cos(rst_a) + 4, $fn = 16);
    translate(rst_out) rst_dir() translate([0, 0, -1.2]) cylinder(d1 = rst_hole_d - 0.3, d2 = rst_hole_d + 2.6, h = 1.3 + 0.01, $fn = 24);   // starts inside the channel: no coincident ring
}
module body() {
    difference() {
        union() {
            shell_solid();
            for (r = [false, true]) node(r);
            for (b = stem_bosses) translate([b[0], b[1], H - 1]) cylinder(r = boss_or, h = boss_h + 1);
            brow(ox0, -1, sd_c[0], sd_open[0] + 2*sd_flare + 4, sd_c[1] + 4.6);   // over the open SD slot
            brow(ox1, 1, yc, usb_open[0] + 4, usb_z + usb_open[1]/2 + 0.3, 1.1, 1.8);   // embedded: the top roll starts here  // over the USB plug
            cable_clip();
            rst_brow();
        }
        // cavity
        translate([cav[0], cav[1], cap_t - 1]) cube([cav[2] - cav[0], cav[3] - cav[1], z_ceil - cap_t + 1]);
        // IO0 (Y-) and MB-RST (Y+) button slots (the stack slides in from below) + pin holes.
        // [S] MB RST is dead on Tinytronics shields; the CAM's own RST faces the MB between the boards
        // and cannot be reached from a wall -> reset = USB power cycle (see README).
        for (r = [false, true]) {
            y0 = r ? cav[3] - eps : cav[1] - btn_protr - 0.4;
            translate([btn_x - 2.6, y0, cap_t - 1]) cube([5.2, btn_protr + 0.4 + eps, z_btn + 2.5 - cap_t + 1]);
            translate([btn_x, r ? cav[3] : cav[1], z_btn]) rotate([r ? -90 : 90, 0, 0]) {
                cylinder(d = pin_hole_d, h = 10, $fn = 16);
                translate([0, 0, wall + 1.1 - node_in - 1.2]) cylinder(d1 = pin_hole_d, d2 = 4.5, h = 1.6, $fn = 24);
            }
        }
        // CAM RST channel (angled, paper clip) with a countersink at the outer face, and its label
        rst_channel();
        rst_label_cut();
        // open SD slot, USB opening
        sd_slot();
        x_slot(cav[2] - 0.5, ox1 + 2, yc, usb_z, usb_open[0], usb_open[1], 2.0);
        // inserts: A1-A4 = cap (four shoulders, from below), B1, B2 = stem (top bosses, from above)
        for (s = shoulders) translate([s[0], s[1], cap_t - eps]) cylinder(d = m3_insert_d, h = m3_insert_depth + eps);
        for (b = stem_bosses) translate([b[0], b[1], H + boss_h - m3_insert_depth]) cylinder(d = m3_insert_d, h = m3_insert_depth + 1);
        // leaf vents (IO0 wall) and vein texture (both walls)
        ywall_cut(wall + 0.1, 1.0, false) for (g = vsegs_l) seg2d(g[0], g[1], g[2], g[3]);
        for (r = [false, true]) ywall_cut(0.5, 1.0, r) grooves2d(r);
        // logo (RST wall), reads upright with the lens down
        if (branding) logo_place() translate([0, 0, -branding_depth]) linear_extrude(branding_depth + 1) logo2d_pocket();
    }
    // MB stops: edge ledges along both long walls (clear of the header tails) + one cross rib
    zl = z_mbb + mb_gap;
    for (r = [false, true]) {
        y0 = r ? cam_w - 0.9 : cav[1] - eps;
        translate([mb_x0 + 0.2, y0, zl]) cube([btn_x - 2.6 - mb_x0 - 0.4, 0.9 + clr + eps, z_ceil - zl + eps]);
    }
    translate([27, cav[1] - eps, zl]) cube([2, cav[3] - cav[1] + 2*eps, z_ceil - zl + eps]);
}
module body_g() if (body_stl != "") translate([0, 0, cap_t]) import(body_stl); else body();
// logo, 2D: the shared mark drawn at 28 (no warning) and scaled; grooves thinned so gaps >= logo_gap_min
module logo2d_raw() scale(branding_logo_h/28) trellis_badge_2d(28, 6, "row", false);
module logo2d_pocket() offset(delta = -max(0, (logo_gap_min - 0.6*branding_logo_h/28)/2)) logo2d_raw();
module logo_place() translate([logo_c[0], oy1, logo_c[1]]) multmatrix([[-1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0], [0, 0, 0, 1]]) children();

// =====================================================================
//  CAP  (lens face with the sunk hood; 4 x M3 into A1-A4)
// =====================================================================
module lip2d(g) difference() {
    translate([cav[0] + tol - g, cav[1] + tol - g]) square([cav[2] - cav[0] - 2*tol + 2*g, cav[3] - cav[1] - 2*tol + 2*g]);
    translate([cav[0] + tol + lip_t, cav[1] + tol + lip_t]) square([cav[2] - cav[0] - 2*tol - 2*lip_t, cav[3] - cav[1] - 2*tol - 2*lip_t]);
}
// hood: field-of-view cone (+5 deg margin) from the cap face up to the lens bore, then the bore
module hood_void() translate([lens_xy[0], lens_xy[1], 0]) {
    translate([0, 0, -1]) cylinder(r1 = fov_r(-1), r2 = bore_r, h = z_join + 1, $fn = 72);
    translate([0, 0, z_join - eps]) cylinder(r = bore_r, h = z_seat - z_join + 1, $fn = 48);
    // 0.4 mm 45 deg chamfer at the mouth (elephant foot, clean edge)
    translate([0, 0, -eps]) cylinder(r1 = hood_rin_mouth + 0.4, r2 = hood_rin_mouth - 0.4*tan(cone_a) - 0.1, h = 0.4 + eps, $fn = 72);
}
module cap() {
    difference() {
        union() {
            // plate (bottom edge chamfered 0.4 against elephant foot)
            linear_extrude(0.2) offset(delta = -0.3) plan2d();
            translate([0, 0, 0.2]) linear_extrude(0.2) offset(delta = -0.15) plan2d();
            translate([0, 0, 0.4]) linear_extrude(cap_t - 0.4) plan2d();
            // lip inside the body walls (all round, 0.4 clear of the walls)
            translate([0, 0, cap_t - eps]) linear_extrude(lip_h + eps) lip2d(0);
            // lens boss (holds the sunk hood) + square clip (collar) with a lead-in
            translate([lens_xy[0], lens_xy[1], 0]) cylinder(r = boss_r, h = z_seat, $fn = 64);
            translate([lens_xy[0], lens_xy[1], z_seat - eps]) difference() {
                translate([-clip_in/2 - collar_w, -clip_in/2 - collar_w, 0])
                    cube([clip_in + 2*collar_w, clip_in + 2*collar_w, collar_h + eps]);
                translate([0, 0, -1]) linear_extrude(collar_h + 2) square(clip_in, center = true);
                translate([0, 0, collar_h - 0.6]) linear_extrude(0.6 + eps, scale = (clip_in + 1.2)/clip_in)
                    square(clip_in, center = true);
            }
            // board posts (tops = the CAM's camera-side face) with tapered feet (they are 13.5 mm tall)
            intersection() {
                for (b = posts) hull() {
                    translate([b[0], b[1], cap_t - eps]) cube([b[2] - b[0], b[3] - b[1], z_pf - cap_t + eps]);
                    translate([b[0] - 1.6, b[1] - 1.6, cap_t - eps]) cube([b[2] - b[0] + 3.2, b[3] - b[1] + 3.2, 1]);
                }
                translate([cav[0] + tol + 0.05, cav[1] + tol + 0.05, 0]) cube([cav[2] - cav[0] - 2*tol - 0.1, cav[3] - cav[1] - 2*tol - 0.1, 50]);
            }
            // flash-LED baffle: a box round the LED on the solid plate (no hole), the body wall closes its +Y side
            translate([0, 0, cap_t - eps]) linear_extrude(cup_top - cap_t + eps) difference() {
                translate([cup_box[0], cup_box[1]]) square([cup_box[2] - cup_box[0], cup_box[3] - cup_box[1]]);
                translate([flash_xy[0] - cup_in/2, flash_xy[1] - cup_in/2]) square([cup_in, cup_in + 10]);
            }
        }
        hood_void();
        // cap screws (A1-A4), leaflet vents
        for (s = shoulders) translate([s[0], s[1], -1]) cylinder(d = m3_clear_d, h = cap_t + 2);
        translate([0, 0, -1]) linear_extrude(cap_t + 2) for (g = cap_segs) seg2d(g[0], g[1], g[2], g[3]);
    }
}

// =====================================================================
//  STEM  (leaf saddle + GoPro fingers, geometry as hardware/case)
// =====================================================================
leaf_a = 20.5;  leaf_b = 15.5;  leaf_off = -1;   // leaf half-length / half-width; centre offset from stem_x
leaf_c = (leaf_a*leaf_a - leaf_b*leaf_b)/(2*leaf_b);  leaf_R = leaf_c + leaf_b;
leaf_flat = -(mount_hole_h + sqrt(2)*prong_r) + (bolt_x - stem_x);   // flat petiole end (bed face) = the gusset end, rel. to stem_x
module leaf2d() intersection() {
    translate([leaf_off, -leaf_c]) circle(r = leaf_R, $fn = 120);
    translate([leaf_off, leaf_c]) circle(r = leaf_R, $fn = 120);
    translate([leaf_flat, -50]) square([100, 100]);
}
// back_finger_2d of hardware/case/trellis_case.scad: u = out from the plate, v = along the root
module finger_2d() difference() {
    union() {
        hull() {
            translate([-0.6, -prong_r]) square([0.6, prong_r + mount_hole_h + sqrt(2)*prong_r]);
            translate([mount_hole_h, 0]) circle(r = prong_r);
        }
        if (prong_end_fillet > 0) translate([0, -prong_r]) difference() {
            translate([-0.6, -prong_end_fillet]) square([prong_end_fillet + 0.6, prong_end_fillet + eps]);
            translate([prong_end_fillet, -prong_end_fillet]) circle(r = prong_end_fillet);
        }
    }
    translate([mount_hole_h, 0]) circle(d = mount_hole_d);
}
// (u, v) -> world: Z = z_plt + u, X = bolt_x - v (the 45 deg gusset points to -X); w -> Y
module finger_place(y0) multmatrix([[0, -1, 0, bolt_x], [0, 0, 1, y0], [1, 0, 0, z_plt], [0, 0, 0, 1]]) children();
prong_tot = mount_prongs*prong_t + (mount_prongs - 1)*prong_gap;
module stem() {
    difference() {
        union() {
            translate([stem_x, yc, z_plb]) linear_extrude(plate_t) leaf2d();
            // petiole collar at the gusset end: the flat face the stem prints on (no brim)
            translate([stem_x + leaf_flat, yc, 0]) rotate([0, 90, 0]) linear_extrude(st_collar_t)
                translate([-(z_plt + st_collar_up + st_collar_z0)/2, 0]) rrect(-(z_plt + st_collar_up - st_collar_z0)/2, -st_collar_w/2, (z_plt + st_collar_up - st_collar_z0)/2, st_collar_w/2, 2);
            for (i = [0:mount_prongs - 1]) finger_place(yc - prong_tot/2 + i*(prong_t + prong_gap))
                linear_extrude(prong_t) finger_2d();
            // concave root fillets on both faces of every finger, clipped to the finger outline
            intersection() {
                for (i = [0:mount_prongs - 1], s = [0, 1]) let(yf = yc - prong_tot/2 + i*(prong_t + prong_gap) + s*prong_t, d = s ? 1 : -1)
                    translate([bolt_x - 40, yf, z_plt - eps]) rotate([90, 0, 90]) linear_extrude(60)
                        difference() { translate([min(0, d*prong_fillet), 0]) square([prong_fillet, prong_fillet]);
                                       translate([d*prong_fillet, prong_fillet]) circle(r = prong_fillet, $fn = 24); }
                finger_place(yc - 20) linear_extrude(40) finger_2d();
            }
        }
        // sockets over the body bosses (0.4 clear per side), screw holes (teardrops point to +X = up in print)
        for (b = stem_bosses) {
            translate([b[0], b[1], z_plb - eps]) teardrop_z(2*(boss_or + socket_clr), socket_d + eps);
            translate([b[0], b[1], z_plb - 1]) teardrop_z(m3_clear_d, plate_t + 2);
        }
        // leaf veins (0.4 mm grooves) leaving the midrib (fingers) toward the margin
        for (s = [-1, 1], t = [-10, -2, 6]) translate([stem_x + t, yc + s*6.2, z_plt - 0.4])
            rotate(s*35) translate([0, -0.35, 0]) cube([9 - abs(t)*0.25, 0.7, 1]);
    }
}

// =====================================================================
//  PLACEHOLDER BOARDS (assembly / section only)
// =====================================================================
module bx(x0, y0, z0, x1, y1, z1, c) color(c) translate([x0, y0, z0]) cube([x1 - x0, y1 - y0, z1 - z0]);
module boards() {
    // ESP32-CAM
    bx(0, 0, z_pf, cam_l, cam_w, z_pb, "ForestGreen");
    bx(cam_l - ant_l - 17.5, 4.5, z_pb, cam_l - ant_l, 22.5, z_pb + 3.1, "Silver");       // ESP32-S shield
    bx(cam_l - ant_l, 4.5, z_pb, cam_l - 0.5, 22.5, z_pb + 0.8, "DarkGreen");            // module antenna
    for (y = [pin_y, cam_w - pin_y]) {
        bx(pin_x0 - 1.27, y - 1.27, z_pb, pin_x0 + (pin_n - 0.5)*pin_p, y + 1.27, z_pb + male_spacer, "Black");
        bx(pin_x0 - 1.27, y - 1.27, z_pb + male_spacer, pin_x0 + (pin_n - 0.5)*pin_p, y + 1.27, z_mbf, "DimGray");  // MB female
        for (i = [0:pin_n - 1]) bx(pin_x0 + i*pin_p - 0.32, y - 0.32, z_pf - tail_front, pin_x0 + i*pin_p + 0.32, y + 0.32, z_pf, "Gold");
    }
    bx(0, sd_y[0], z_pf - sd_h, sd_x1, sd_y[1], z_pf, "Silver");                         // microSD socket
    bx(-0.2, sd_c[0] - card_w/2, sd_c[1] - 0.4, 15, sd_c[0] + card_w/2, sd_c[1] + 0.4, "RoyalBlue");  // card
    bx(fpc_conn[0], fpc_conn[2], z_pf - 1.2, fpc_conn[1], fpc_conn[3], z_pf, "Beige");
    bx(lens_xy[0] + holder/2 - 0.5, lens_xy[1] - 4, z_seat + holder_h, fpc_conn[0] + 1, lens_xy[1] + 4, z_seat + holder_h + 0.2, "Orange");
    bx(flash_xy[0] - flash_sz/2, flash_xy[1] - flash_sz/2, z_pf - 1.0, flash_xy[0] + flash_sz/2, flash_xy[1] + flash_sz/2, z_pf, "Yellow");
    // OV2640 module
    color("DimGray") translate([lens_xy[0] - holder/2, lens_xy[1] - holder/2, z_seat]) cube([holder, holder, holder_h]);
    color("Black") translate([lens_xy[0], lens_xy[1], z_tip]) cylinder(d = lens_d, h = barrel);
    color("Black") translate([lens_xy[0] - holder/2, lens_xy[1] - holder/2, z_seat + holder_h]) cube([holder, holder, tape]);
    // MB shield
    bx(mb_x0, 0, z_mbf, mb_x1, mb_w, z_mbb, "SteelBlue");
    bx(mb_x1 - 5.5, yc - usb_hw[0]/2, z_mbf - usb_hw[1], mb_x1 + usb_protr, yc + usb_hw[0]/2, z_mbf, "Silver");
    bx(btn_x - 2, -btn_protr, z_mbf - btn_h, btn_x + 2, 2.5, z_mbf, "White");
    bx(btn_x - 2, mb_w - 2.5, z_mbf - btn_h, btn_x + 2, mb_w + btn_protr, z_mbf, "White");
    color("White") translate([cam_rst_pos[0] - 1.5, cam_rst_pos[1] - 1.5, z_pb]) cube([3, 3, cam_rst_h]);   // CAM RST button
    // micro-USB plug
    color("Gray") translate([ox1, yc - 5.25, usb_z - 3.5]) cube([16, 10.5, 7]);
    color("Black") translate([ox1 + 16, yc, usb_z]) rotate([0, 90, 0]) cylinder(d = cable_d, h = 12);
    if (show_keepout) color([1, 0, 0, 0.35]) translate([ant_box[0], ant_box[1], ant_box[2]])
        cube([ant_box[3] - ant_box[0], ant_box[4] - ant_box[1], ant_box[5] - ant_box[2]]);
}

// =====================================================================
//  OUTPUT
// =====================================================================
c_body = [0.55, 0.72, 0.52];  c_cap = [0.45, 0.62, 0.42];  c_stem = [0.50, 0.66, 0.46];
module shell_col(c) color(xray ? concat(c, [0.35]) : c) children();
module ccut() if (cutaway) intersection() { children(); translate([-50, lens_xy[1], -50]) cube([200, 100, 200]); } else children();
module assembly(e) {
    ccut() shell_col(c_body) body_g();
    translate([0, 0, -2*e]) ccut() shell_col(c_cap) cap();
    translate([0, 0, -1.1*e]) ccut() boards();
    translate([0, 0, 1.2*e]) ccut() shell_col(c_stem) stem();
}
// 2D slice at the lens plane, laid flat in (x, z)
module sl(c, dz = 0) color(c) translate([0, 0, dz]) linear_extrude(0.1)
    projection(cut = true) rotate([-90, 0, 0]) translate([0, -lens_xy[1], 0]) children();
module label(t, x, z, s = 1.6) color("Black") translate([x, z, 1]) linear_extrude(0.1) text(t, size = s, font = "Liberation Sans");

if (part == "assembly") assembly(explode);
else if (part == "exploded") assembly(explode > 0 ? explode : 18);
else if (part == "body") { if (print_orient) translate([0, 0, -cap_t]) body(); else body(); }
else if (part == "cap") cap();
else if (part == "stem") { if (print_orient) translate([0, 0, -(stem_x + leaf_flat)]) rotate([0, -90, 0]) stem(); else stem(); }
else if (part == "section") {
    sl(c_body) body_g();
    sl(c_cap, 0.02) cap();
    sl(c_stem, 0.02) stem();
    sl("ForestGreen", 0.05) boards();
    label("Trellis-CAM Lite: section at the lens axis (Y = 13.5), seen from the IO0 side", -8, H + 16, 2);
    label("stem saddle (fingers are either side of this plane)", 0, z_plt + 1.5, 1.4);
    label("open SD slot", ox0 - 17, sd_c[1] - 0.6);
    label("micro-USB + plug", ox1 + 1, usb_z + 5.5);
    label("MB shield", 14, z_mbb + 0.5, 1.2);
    label("ESP32-CAM", 3, z_pb + 0.4, 1.2);
    label("antenna zone", cam_l - ant_l - 1, z_pb + 2.2, 1.2);
    label("OV2640 in clip", lens_xy[0] + 6.5, z_seat + 0.5, 1.2);
    label("hood cone (sunk into the cap)", lens_xy[0] - 14, -3.5, 1.6);
    label("cap: 4 x M3 (A1-A4)", 30, -3.5, 1.6);
    label("board post", cam_l - 6, z_pf - 4, 1.2);
}
