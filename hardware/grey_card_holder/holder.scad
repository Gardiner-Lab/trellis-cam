// Trellis Cam - grey / white reference card holder (parametric, supportless PETG).
//
// A matte-black frame that holds a commercial grey card (or a printed tab wrapped in white PTFE
// thread-seal tape) flat, with two ArUco 4x4 markers (cv2.aruco DICT_4X4_50) left and right of the
// window so device/trellis_cam/refpatch.py finds the patch even if the tray moves.
//
// Parts (set `part`):
//   "plate"   card frame, printed face up (exported per insert)
//   "tab"     the PTFE-tape tab (insert = "ptfe_tab")
//   "clip"    tray-rim clip mount          (printed on its side, as exported)
//   "stake"   soil stake mount             (printed on its side)
//   "post"    stand: slotted post with a soil point (printed flat)
//   "slider"  stand: height-adjustable carrier for the plate (printed on its side)
//   "preview" the three mounting variants assembled (for preview.png)
//   "assembly" plate + `mount` assembled, in use orientation
//
// Card slides in from the open FRONT edge under 45-degree lips on the back and both sides and is
// stopped by two M3 screws standing up in the front strip. The plate tilts `tilt` degrees back so
// water runs off the card to the back lip, out through two drain notches; the floor under the card
// is open. Fasteners: M3 only (project standard).
//
// Coordinates: x right, y towards the BACK (mount tongue), z up (towards the camera).
// refpatch.LAYOUTS uses y DOWN from the window centre; the numbers are echoed as REFPATCH_LAYOUT.

/* [What to make] */
part = "plate";        // [plate, tab, clip, stake, post, slider, preview, assembly]
insert = "card85";     // [card85, tile50, card4x6, ptfe_tab, mini109, custom]
mount = "clip";        // [clip, stake, stand] (for part = "assembly")
markers = "sticker";   // [sticker, relief, none] sticker = 0.4 mm recess for the printed stickers
holder_index = 0;      // relief markers only: which holder (ids 10*index + 2*type + side)

/* [Custom insert] */
custom_w = 85.6;       // card width (along the frame)
custom_h = 54.0;       // card depth (front to back)
custom_t = 0.8;        // card thickness - measure it

/* [Mounting] */
tilt = 5;              // degrees, front edge up: water drains to the back lip
rim_t = 4.0;           // tray rim / wall thickness the clip straddles (measure, add nothing)
rim_h = 14;            // how far the clip reaches down over the rim
stake_len = 120;       // stake below the pad
post_len = 200;        // stand post length (incl. 12 mm soil point)
slider_h = 32;         // stand slider channel height

/* [Hidden] */
$fn = 48;
clr = 0.4;             // card clearance in x/y
t_clr = 0.4;           // card clearance in thickness
lip = 2.0;             // lip overlap over the card (back + sides) = 45-degree chamfer height
lip_top = 0.8;         // vertical part of the lip above the chamfer
frame = 3.0;           // solid frame outside the pocket (back + sides)
front = 8.0;           // front strip (keeper screws)
wing = 44.0;           // marker wing width
marker = 30.0;         // ArUco black square
sticker = 40.0;        // sticker incl. 5 mm white quiet zone
sticker_recess = 0.4;
relief_h = 0.6;        // raised white parts for a 2-colour print (filament change at the top)
floor_t = 2.0;
ledge = 3.0;           // card support ledge around the floor opening
tongue_w = 30; tongue_l = 20; tongue_t = 4.0;
hole_d = 3.4;          // M3 clearance
pilot_d = 2.8;         // M3 self-tapping pilot (keeper screws)
hole_dx = 8; hole_y = 7;  // tongue/pad holes (x = +-8, 7 mm behind the plate's back edge)
pad_t = 4.0;
drain_w = 6.0;

// tab for PTFE tape: tape (8+ layers, ~0.08 mm each, wrapped round the edges) adds ~0.7 mm a side
tab_w = 84.0; tab_h = 53.4; tab_t = 1.2;
ptfe_t = tab_t + 1.6;  // wrapped thickness (measure yours; pocket = this + t_clr)

function preset(n) =
    n == "card85"   ? [85.6, 55.0, 0.8] :   // ISO credit card 85.6 x 54 and 85 x 55 pocket cards
    n == "tile50"   ? [50.0, 50.0, 3.0] :   // 50 x 50 tile (PTFE sheet / ceramic) - set thickness
    n == "card4x6"  ? [101.6, 152.4, 1.0] : // 4 x 6 in, portrait to fit a 250 x 210 bed
    n == "ptfe_tab" ? [85.6, 55.0, ptfe_t] :
    n == "mini109"  ? [109.0, 63.5, 2.0] :  // 109 x 63.5 "mini" card (Calibrite Gray Balance Mini)
                      [custom_w, custom_h, custom_t];
function type_of(n) = n == "card85" ? 0 : n == "tile50" ? 1 : n == "card4x6" ? 2 :
                      n == "ptfe_tab" ? 3 : n == "mini109" ? 4 : 0;

P = preset(insert);
cw = P[0]; ch = P[1]; ct = P[2];
pw = cw + clr; ph = ch + clr; pt = ct + t_clr;
z_pocket = floor_t;
z_top = floor_t + pt + lip + lip_top;
ww = pw - 2 * lip;                 // visible window width
y_card_front = ph / 2 - ch;        // card pushed against the back
y_win_back = ph / 2 - lip;
wh = y_win_back - y_card_front;    // visible depth
y_wc = (y_win_back + y_card_front) / 2;
Y0 = -ph / 2 - front;              // plate front edge
Y1 = ph / 2 + frame;               // plate back edge
PW = pw + 2 * frame + 2 * wing;
mx = pw / 2 + frame + wing / 2;
my = (Y0 + Y1) / 2;

echo(str("REFPATCH_LAYOUT ", insert, " type=", type_of(insert), " window=", ww, "x", wh,
         " marker_xy=", mx, ",", -(my - y_wc), " marker_mm=", marker,
         " plate=", PW, "x", Y1 - Y0, "x", z_top));

// ---------------------------------------------------------------------------------------------
// ArUco bits (generated by build.py from cv2.aruco; 4x4 inner bits, row 0 = top, 1 = white)
include <aruco_4x4_50.scad>

module marker_relief(id) {
    m = marker / 6;
    bits = ARUCO_4X4_50[id];
    // white quiet zone ring
    difference() {
        square(sticker, center = true);
        square(marker, center = true);
    }
    for (r = [0:3], c = [0:3]) if (bits[r][c] == 1)
        translate([-marker / 2 + (c + 1) * m, marker / 2 - (r + 2) * m]) square(m);
}

// ---------------------------------------------------------------------------------------------
module teardrop2d(d) {  // tip towards +x (print "up" for the side-printed mounts)
    hull() { circle(d = d); translate([d / 2 * 1.414, 0]) circle(d = 0.01); }
}

module plate() {
    difference() {
        union() {
            translate([-PW / 2, Y0, 0]) cube([PW, Y1 - Y0, z_top]);
            translate([-tongue_w / 2, Y1 - 0.01, 0]) cube([tongue_w, tongue_l + 0.01, tongue_t]);
        }
        // pocket, open to the front
        translate([-pw / 2, Y0 - 1, z_pocket]) cube([pw, ph / 2 - Y0 + 1, pt]);
        // 45-degree lips (back + sides): self-supporting
        hull() {
            translate([-pw / 2, Y0 - 1, z_pocket + pt - 0.01]) cube([pw, ph / 2 - Y0 + 1, 0.01]);
            translate([-ww / 2, Y0 - 1, z_pocket + pt + lip - 0.01]) cube([ww, y_win_back - Y0 + 1, 0.01]);
        }
        // window
        translate([-ww / 2, Y0 - 1, z_pocket + pt]) cube([ww, y_win_back - Y0 + 1, z_top]);
        // floor opening (drainage, less plastic): card rests on a 3 mm ledge
        translate([-pw / 2 + ledge, -ph / 2 + ledge, -1]) cube([pw - 2 * ledge, ph - 2 * ledge, floor_t + 2]);
        // drain notches through the back lip and frame
        for (s = [-1, 1]) translate([s * pw / 4 - drain_w / 2, ph / 2 - lip - 1, z_pocket])
            cube([drain_w, frame + lip + 2, z_top]);
        // keeper screws (M3 x 6 from below, self-tapping): stand up in front of the card
        for (s = [-1, 1]) translate([s * pw / 4, -ph / 2 - 2.2, -1]) cylinder(d = pilot_d, h = floor_t + 2);
        // tongue holes
        for (s = [-1, 1]) translate([s * hole_dx, Y1 + hole_y, -1]) cylinder(d = hole_d, h = tongue_t + 2);
        // sticker recesses
        if (markers == "sticker") for (s = [-1, 1])
            translate([s * mx - (sticker + 0.6) / 2, my - (sticker + 0.6) / 2, z_top - sticker_recess])
                cube([sticker + 0.6, sticker + 0.6, 1]);
    }
    if (markers == "relief") for (side = [0, 1])
        color("white") translate([(side == 0 ? -1 : 1) * mx, my, z_top - 0.01])
            linear_extrude(relief_h + 0.01)
                marker_relief(10 * holder_index + 2 * type_of(insert) + side);
}

module tab() {  // printed tab for PTFE tape (white filament preferred)
    r = 3;
    hull() for (sx = [-1, 1], sy = [-1, 1])
        translate([sx * (tab_w / 2 - r), sy * (tab_h / 2 - r), 0]) {
            cylinder(r = r - 0.4, h = tab_t);
            translate([0, 0, 0.4]) cylinder(r = r, h = tab_t - 0.8);
        }
}

// ---------------------------------------------------------------------------------------------
// Mounts. Local frame: origin = plate back edge at the tongue's underside; the plate extends to
// -y. The pad (under the tongue) is tilted by `tilt` (front up). Profiles live in the y-z plane and
// are extruded along x (30 mm), so the mounts print on their side without supports.

module pad2d() {  // pad cross-section (y, z), untilted
    translate([0, -pad_t]) square([tongue_l, pad_t]);
}

module tilted() { rotate([-tilt, 0, 0]) children(); }

module pad_holes() {  // perpendicular to the pad; teardrop points to +x (print up)
    tilted() for (s = [-1, 1]) translate([s * hole_dx, hole_y, -pad_t - 20])
        linear_extrude(40) teardrop2d(hole_d);
}

module extrude_x(w = tongue_w) {
    rotate([90, 0, 90]) translate([0, 0, -w / 2]) linear_extrude(w) children();
}

module clip_body() {
    g0 = 14;                    // rim gap starts here (outer leg clears the M3 nuts under the holes)
    leg = 3.0;
    yin = g0 + rim_t;
    difference() {
        union() {
            hull() {
                tilted() extrude_x() pad2d();
                extrude_x() translate([g0 - leg, -pad_t - 1]) square([yin + leg - (g0 - leg), 1]);
            }
            extrude_x() {
                translate([g0 - leg, -pad_t - rim_h]) square([leg, rim_h + 0.01]);     // outer leg
                translate([yin, -pad_t - rim_h * 0.7]) square([leg, rim_h * 0.7 + 0.01]); // inner leg
                // small grip bump on the inner leg
                translate([yin, -pad_t - rim_h * 0.7 + 2]) circle(r = 0.6, $fn = 12);
            }
        }
        // rim gap
        extrude_x(tongue_w + 2) translate([g0, -pad_t - rim_h - 1]) square([rim_t, rim_h + 1]);
        pad_holes();
    }
}

module stake_body() {
    b0 = 12; bt = 4.0;
    difference() {
        union() {
            hull() {
                tilted() extrude_x() pad2d();
                extrude_x() translate([b0, -pad_t - 2]) square([bt, 2]);
            }
            intersection() {
                extrude_x() translate([b0, -pad_t - stake_len]) square([bt, stake_len]);
                // point: 12 mm long, <= 45 degrees in print orientation
                rotate([90, 0, 0]) linear_extrude(200, center = true)
                    polygon([[-15, 0], [15, 0], [15, -pad_t - stake_len + 12], [0, -pad_t - stake_len],
                             [-15, -pad_t - stake_len + 12]]);
            }
            // thicker upper blade (full width, so it prints without overhangs)
            extrude_x() translate([b0 + bt - 0.01, -pad_t - stake_len * 0.5]) square([2.5, stake_len * 0.5]);
        }
        pad_holes();
    }
}

post_w = 16; post_t = 5.0; slot_w = 3.4;
module post() {  // printed flat, z up in use = y in print
    difference() {
        linear_extrude(post_t) polygon([[-post_w / 2, 12], [0, 0], [post_w / 2, 12],
                                        [post_w / 2, post_len], [-post_w / 2, post_len]]);
        hull() for (y = [40, post_len - 6]) translate([0, y, -1]) cylinder(d = slot_w, h = post_t + 2);
        // zip-tie slots near the bottom (tie the post to the tray wall instead of staking it)
        for (y = [20, 30]) translate([-5, y - 1.5, -1]) cube([10, 3, post_t + 2]);
    }
}

module slider_body() {
    c0 = 12; wt = 3.0; gap = post_t + 0.4;
    yb = c0 + wt + gap + wt;
    difference() {
        union() {
            hull() {
                tilted() extrude_x() pad2d();
                extrude_x() translate([c0, -pad_t - 2]) square([yb - c0, 2]);
            }
            extrude_x() {
                translate([c0, -pad_t - slider_h]) square([wt, slider_h + 0.01]);
                translate([c0 + wt + gap, -pad_t - slider_h]) square([wt, slider_h + 0.01]);
            }
        }
        // post channel (open on both x sides; the clamp screw in the slot locates it)
        extrude_x(tongue_w + 2) translate([c0 + wt, -pad_t - slider_h - 1]) square([gap, slider_h + 1 - 0.01]);
        // clamp screw M3 x 16 + nut, through both walls and the post slot
        for (z = [-pad_t - slider_h * 0.35, -pad_t - slider_h * 0.8])
            translate([0, c0 - 1, z]) rotate([-90, 0, 0]) linear_extrude(yb - c0 + 2) teardrop2d(hole_d);
        pad_holes();
    }
}

module on_side() {  // print orientation for the side-printed mounts: world x -> print z
    translate([0, 0, tongue_w / 2]) rotate([0, -90, 0]) children();
}

// plate placed on a mount (plate's back edge at the mount origin), in use orientation
module plate_on_mount() {
    tilted() translate([0, -Y1, 0]) plate_with_card();
}

module plate_with_card() {
    color([0.12, 0.12, 0.12]) plate();
    // the card (preview only)
    if (insert == "ptfe_tab") color("white") translate([-cw / 2 + 0.1, y_card_front + 0.1, z_pocket])
        cube([cw - 0.2, ch - 0.2, ct]);
    else color([0.47, 0.47, 0.47]) translate([-cw / 2, y_card_front, z_pocket + 0.05]) cube([cw, ch, ct]);
    if (markers == "sticker") for (side = [0, 1])
        translate([(side == 0 ? -1 : 1) * mx, my, z_top - sticker_recess + 0.02]) {
            color("white") translate([-sticker / 2, -sticker / 2, 0]) cube([sticker, sticker, 0.1]);
            color("black") translate([0, 0, 0.1]) linear_extrude(0.1)
                difference() { square(marker, center = true); marker_relief(10 * holder_index + 2 * type_of(insert) + side); }
        }
}

module assembly(m) {
    plate_on_mount();
    color([0.3, 0.3, 0.32]) {
        if (m == "clip") clip_body();
        if (m == "stake") stake_body();
        if (m == "stand") {
            slider_body();
            // post through the channel, slider at mid height
            translate([0, 12 + 3 + 0.2 + post_t, -pad_t - 1 - post_len]) rotate([90, 0, 0]) post();
        }
    }
    // a tray rim section for the clip, for scale
    if (m == "clip") color([0.15, 0.25, 0.15, 0.6]) translate([-40, 12, -pad_t - 40]) cube([80, rim_t, 40]);
}

if (part == "plate") plate();
if (part == "tab") tab();
if (part == "clip") on_side() clip_body();
if (part == "stake") on_side() stake_body();
if (part == "post") post();
if (part == "slider") on_side() slider_body();
if (part == "assembly") assembly(mount);
if (part == "preview") {  // top row: from the front (camera side); bottom row: the mounts, from behind
    for (i = [0:2]) translate([(i - 1) * 215, 0, 0]) assembly(["clip", "stake", "stand"][i]);
    for (i = [0:2]) translate([(i - 1) * 215, 330, 0]) rotate([0, 0, 180]) assembly(["clip", "stake", "stand"][i]);
}
