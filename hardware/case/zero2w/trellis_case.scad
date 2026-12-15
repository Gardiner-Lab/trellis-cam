// =====================================================================
//  Trellis Cam -- parametric 3D-printable case
//  Raspberry Pi Zero 2 W  +  Raspberry Pi Camera Module 3 (standard/wide)
//  GoPro-style 2/3-prong mount.  OpenSCAD 2021.01+.  Units: mm.
// ---------------------------------------------------------------------
//  ARCHITECTURE (why it looks like this)
//   * "body" = chassis: floor plate + front wall.  Carries the camera
//     (M2 bosses on the front wall), the lens aperture / window pocket,
//     floor vents and the bottom GoPro fingers.
//     Printed FRONT FACE DOWN: bosses grow straight up, the fingers sit
//     flush on the bed -> no supports.
//   * "lid"  = cover: top + back + two sides (open bottom & front).
//     Carries the Pi Zero 2 W (hung from the ceiling on M2.5 standoffs,
//     component side DOWN), the SD-card slot, power cutout, side vents
//     and (optionally) the back GoPro fingers.
//     Printed TOP DOWN (flat top on the bed) -> no supports.
//   * The lid drops over the body and is held by 4x M3 screws driven
//     from underneath the floor into blocks at the bottom of the lid walls.
//   * The Pi sits ABOVE the camera, so the camera is mounted rotated 180
//     degrees (FPC connector at the top).  The image must be rotated 180
//     in software (rpicam-* --rotation 180, or Picamera2
//     Transform(hflip=1, vflip=1)).  This orientation gives one gentle
//     90-degree ribbon bend AND the correct contact orientation for the
//     standard same-side Pi Zero camera cable.
//
//  Coordinates (assembled, in use): X = toward the lens (front),
//  Y = across, Z = up.  Origin = back-left-bottom outer corner.
// =====================================================================

/* [Output] */
part = "assembly";          // [body, lid, assembly, inlay]  inlay = two-colour branding insert (print with the lid)
print_orient = true;        // body/lid: rotate into print orientation for STL export
show_keepout = true;        // assembly: show assumed Wi-Fi antenna keep-out zone
explode = 0;                // assembly: lift the lid by this many mm
cutaway = false;            // assembly: cut the shells at the lens axis to see inside

/* [Camera] */
cam_variant = "standard";   // [standard, wide]  (PCB/holes identical, lens stack differs)
cam_fix = "insert";         // [selftap, insert]  M2 camera screws
window = true;              // recess for a thin protective window on the front face
window_d = 15;              // window disc diameter (e.g. 15 mm x 1 mm acrylic / cover glass)
window_t = 1.0;             // window thickness

/* [Pi] */
pi_fix = "insert";          // [selftap, insert]  M2.5 Pi screws
pi_standoff_h = 5.5;          // gap between lid ceiling and back of the Pi PCB (clears header solder tails)
with_header_rtc = true;     // Pi Zero 2 WH header + Adafruit PiRTC (ADA4282) on pins 1-6
header_h = 8.5;             // male header height above the PCB (component face)
header_tail = 3.0;          // ASSUMED header solder tails on the back face
rtc_stack_h = 17;           // PiRTC 13.6 mm tall (Adafruit) seated on 2.5 mm header plastic + margin
rtc_l = 21.3;  rtc_w = 20;  // PiRTC footprint (Adafruit product page)

/* [Lid screws] */
lid_fix = "insert";         // [selftap, insert]  M3 lid screws

/* [Mount] */
mount_pos = "bottom";       // [bottom, back, none]
mount_prongs = 2;           // [2, 3]  2 = camera-side standard (fits normal 3-prong GoPro mounts)
prong_t = 3.0;              // finger thickness          (community std ~3.0)
prong_gap = 3.2;            // gap between fingers        (community std 3.1-3.3)
prong_r = 7.5;              // finger end radius          (15 mm wide fingers)
mount_hole_d = 5.2;         // M5 thumb screw clearance
mount_hole_h = 9;           // bolt axis distance from the pad surface (>= prong_r for rotation)
back_mount_z = 8;           // back mount: bolt height above case bottom
mount_pad = 2.5;            // doubler pad between the wall and the fingers, 45 deg chamfered edges (0 = off)
prong_fillet = 1.2;         // concave root fillet on both faces of every finger (<= mount_hole_h - prong_r - 0.3)
prong_gusset = 3;           // bottom mount: in-plane gusset behind the fingers' back edge
ef_chamfer = 0.4;           // bottom mount: 45 deg chamfer on the bed-side edges of fingers + pad (elephant foot)

/* [Branding] */
branding = "logo+text";     // [logo+text, logo, none]  Trellis Cam badge on the lid top (see ../branding/branding.scad)
branding_face = "top";      // [top]
branding_depth = 0.4;       // deboss depth: 2 layers; top_t - depth >= 1.6 mm
branding_logo_h = 28;       // logo height (mm); >= 28 keeps every line >= 0.8 mm and gap >= 0.6 mm
branding_cap = 6;           // wordmark cap height (mm)

/* [Shell & fit] */
tol = 0.25;                 // clearance between body and lid (per side)
wall = 2.0;                 // side / back walls of the lid
top_t = 2.0;                // lid top
floor_t = 2.0;              // body floor
front_t = 3.0;              // body front wall (camera bulkhead)
corner_r = 2.0;             // outer vertical edge radius
vents = true;

/* [Hidden] */
use <../branding/branding.scad>
$fn = 48;
eps = 0.01;

// ---------------------------------------------------------------------
//  Fastener hole sizes -- tune to your inserts / printer
// ---------------------------------------------------------------------
// Defaults = ruthex heat-set inserts (as in hardware/BOM.md):
//   M2   x 4.0 (RX-M2x4,   OD ~3.6)  -> hole 3.2, depth 5.0
//   M2.5 x 5.7 (RX-M2.5x5.7, OD ~4.6) -> hole 4.0, depth 6.7
//   M3   x 5.7 (RX-M3x5.7, OD ~4.6)   -> hole 4.0, depth 6.7
// Depth = insert length + ~1 mm.  Check your insert's datasheet.
m2_selftap_d  = 1.7;   m2_insert_d  = 3.2;   m2_insert_depth  = 5.0;
m25_selftap_d = 2.2;   m25_insert_d = 4.0;   m25_insert_depth = 6.7;
m3_selftap_d  = 2.6;   m3_insert_d  = 4.0;   m3_insert_depth  = 6.7;
m3_clear_d    = 3.4;

// ---------------------------------------------------------------------
//  Raspberry Pi Zero 2 W  (Pi coords: px from the SD-card end,
//  py from the connector (HDMI/USB) edge, component side up)
// ---------------------------------------------------------------------
pi_l = 65;  pi_w = 30;                // VERIFIED (official mechanical drawing)
pi_hole_in = 3.5;                     // VERIFIED holes 3.5 from edges -> 58 x 23
pi_hole_d = 2.75;                     // standard Pi M2.5 clearance (not on drawing)
pi_t = 1.0;                           // ASSUMED PCB thickness
pi_hdmi_x = 12.4;                     // VERIFIED connector centres from SD end
pi_otg_x  = 41.4;                     // VERIFIED
pi_pwr_x  = 54.0;                     // VERIFIED
pi_csi_y  = 15.2;                     // ASSUMED (scaled from drawing) CSI centre
pi_sd_y   = 16.8;                     // ASSUMED (scaled from drawing) microSD centre
pi_sd_protrude = 2.5;                 // ASSUMED card overhang beyond PCB edge
pi_usb_cz = 1.4;                      // ASSUMED micro-USB centre height above PCB
pi_hdmi_h = 3.3;                      // ASSUMED tallest part (mini-HDMI)
csi_cable_dz = 0.6;                   // ASSUMED FPC height above PCB at the CSI latch
pi_led = [53.2, 22.6];                // ASSUMED ACT LED position (Pi coords)
sd_gap = 0.75;                        // Pi SD edge -> back wall inner face
side_gap = 1.0;                       // Pi long edges -> side walls

// ---------------------------------------------------------------------
//  Camera Module 3  (VERIFIED from official std + wide drawings unless noted)
//  "cam z" measured from the FPC-connector edge of the PCB.
// ---------------------------------------------------------------------
cam_w = 25;  cam_h = 23.862;  cam_t = 1.12;
cam_hole_dy = 10.5;                   // holes 2.0 from the sides -> 21 mm spacing
cam_hole_z = [2.0, 14.5];             // -> 12.5 mm spacing
cam_lens_z = 14.4;                    // lens axis from connector edge, centred across
cam_hole_d = 2.2;
cam_housing = 10.8;                   // square sensor/lens housing
is_wide = (cam_variant == "wide");
lens_len   = is_wide ? 8.3  : 6.98;   // PCB front face -> lens tip
housing_dp = is_wide ? 4.07 : 3.875;  // PCB front face -> housing front
nose_d     = is_wide ? 8.0  : 7.0;    // ASSUMED (scaled) lens barrel/nose OD
cam_conn_t = 3.2;                     // connector depth behind PCB (11.3-6.98-1.12)
cam_conn_h = 5.71;
cam_conn_w = 20;                      // ASSUMED
fpc_off = 1.5;                        // ASSUMED FPC plane behind PCB back face

// ---------------------------------------------------------------------
//  Ribbon cable routing
// ---------------------------------------------------------------------
cable_r = 4;                          // bend radius of the single 90 deg bend
cable_straight_pi = 1.5;              // straight run out of the Pi CSI latch
cable_straight_cam = 2.0;             // straight run out of the camera connector
cam_floor_clear = 0.5;                // camera PCB edge above the floor

// =====================================================================
//  DERIVED LAYOUT (do not edit unless you know why)
// =====================================================================
OW = 2*wall + 2*side_gap + pi_w;                       // outer width
pi_x0 = wall + sd_gap;
pi_y0 = wall + side_gap;
cam_zb = floor_t + cam_floor_clear;                    // camera PCB lower edge
cam_zt = cam_zb + cam_h;                               // camera PCB upper (connector) edge
cable_z = cam_zt + cable_straight_cam + cable_r;       // FPC height at the Pi
pi_zf = cable_z + csi_cable_dz;                        // Pi component face (facing down)
pi_zb = pi_zf + pi_t;                                  // Pi back face (facing up)
ceil_z = pi_zb + pi_standoff_h;                        // lid ceiling (inner)
H = ceil_z + top_t;                                    // outer height
x_v = pi_x0 + pi_l + cable_straight_pi + cable_r;      // vertical FPC run
cam_xb = x_v + fpc_off;                                // camera PCB back face
cam_xf = cam_xb + cam_t;                               // camera PCB front face
tip_x = cam_xf + lens_len;
pocket_dp = window ? window_t + 0.2 : 0;
lens_gap = 0.5;                                        // lens tip -> window / outer face
OL = tip_x + lens_gap + pocket_dp;                     // outer length
front_in = OL - front_t;                               // front wall inner face
cam_yc = pi_y0 + pi_w - pi_csi_y;                      // camera centre (Pi is flipped)
lens_z = cam_zt - cam_lens_z;
boss_len = front_in - cam_xf;

// Pi coords -> case XY (Pi rotated 180 deg about its long axis)
function pmap(px, py) = [pi_x0 + px, pi_y0 + pi_w - py];

pi_holes = [for (hx = [pi_hole_in, pi_l - pi_hole_in], hy = [pi_hole_in, pi_w - pi_hole_in]) pmap(hx, hy)];
cam_holes = [for (dy = [-cam_hole_dy, cam_hole_dy], hz = cam_hole_z) [cam_yc + dy, cam_zt - hz]];

// Lid screw blocks (bottom of lid walls).  2 at the back corners,
// 2 just behind the camera PCB.  [x0, y0] lower corner, size blk_l x blk_w.
blk_l = 8;  blk_w = 7;  blk_h = 8;
blk_xs = [wall, cam_xb - 0.5 - blk_l];
blk_ys = [wall, OW - wall - blk_w];
lid_screws = [for (bx = blk_xs, by = blk_ys) [bx + blk_l/2, by + blk_w/2]];

// Mount geometry + bolt position (for keep-out check)
bmz = back_mount_z;
prong_tot = mount_prongs*prong_t + (mount_prongs-1)*prong_gap;
mnt_y = OW/2;  mnt_front = OL;
pad_w = prong_tot + 2*prong_fillet + 6;                                  // pad flat face across Y
bpad_l = 2*prong_r + prong_gusset + 3;                                    // bottom pad flat face along X
bpad_z = [max(bmz - prong_r - 2, mount_pad + 0.5), bmz + mount_hole_h + sqrt(2)*prong_r + 2];   // back pad z range
mount_xy = mount_pos == "bottom" ? [OL - prong_r, OW/2]
         : mount_pos == "back"   ? [-mount_pad - mount_hole_h, OW/2] : [-100, -100];
assert(prong_fillet >= 0 && prong_fillet <= mount_hole_h - prong_r - 0.3,
       "prong_fillet too big: the mating GoPro fingers' round ends would hit it");
assert(2*prong_fillet <= prong_gap - 0.6, "prong_fillet leaves no gap between the fingers");
assert(mount_pad >= 0 && ef_chamfer >= 0 && ef_chamfer <= 0.8, "mount_pad / ef_chamfer out of range");

// ---- Wi-Fi antenna keep-out (ASSUMED: PCB antenna on the connector edge
//      between mini-HDMI and USB-OTG, as on the Zero W) ----
ko_p0 = pmap(17, 9);  ko_p1 = pmap(39, 0);
ko_x = [ko_p0[0], ko_p1[0]];
ko_y = [ko_p0[1], OW];
function in_ko(p, m=3) = p[0] > ko_x[0]-m && p[0] < ko_x[1]+m && p[1] > ko_y[0]-m;

metal = concat(pi_holes, lid_screws, [mount_xy],
               [for (c = cam_holes) [cam_xf, c[0]]]);
for (p = metal) assert(!in_ko(p), str("Fastener inside Wi-Fi keep-out at ", p));

// ---- GPIO header + PiRTC envelope (hangs below the flipped Pi) ----
// Pin 1 corner: Pi coords ~(8.4, 25.2).  PiRTC footprint ASSUMED to sit
// over the Pi from that corner: px 1..1+rtc_l, py 30-rtc_w..30.
rtc_p0 = pmap(1, pi_w);  rtc_p1 = pmap(1 + rtc_l, pi_w - rtc_w);
rtc_box = [[rtc_p0[0], rtc_p0[1], pi_zf - rtc_stack_h],
           [rtc_p1[0] - rtc_p0[0], rtc_p1[1] - rtc_p0[1], rtc_stack_h]];
assert(pi_standoff_h + top_t - 0.8 >= (pi_fix == "insert" ? m25_insert_depth : 5.5), "Pi standoff too short for insert depth");
assert(blk_h - 0.8 >= m3_insert_depth, "Lid screw block too short for M3 insert");
assert(cam_fix != "insert" || boss_len + front_t - 1 >= m2_insert_depth, "Camera boss too short for M2 insert");
if (with_header_rtc) {
    assert(pi_standoff_h >= header_tail + 0.5, "pi_standoff_h too small for header solder tails");
    assert(pi_zf - rtc_stack_h > floor_t + blk_h + 0.5, "No room under the Pi for header + PiRTC");
    assert(rtc_p1[0] < pi_x0 + pi_l - 4, "PiRTC envelope reaches the CSI/cable area");
}

// ---- branding (lid top, deboss; see ../branding/branding.scad) ----
// The top is long and narrow: logo above, "Trellis" / "Cam" below ("stack"),
// centred between the Pi standoffs, whose insert holes end 0.8 mm under the top.
brand_on = branding != "none";
brand_text = branding == "logo+text";
brand_dims = trellis_badge_dims(branding_logo_h, branding_cap, "stack", brand_text);   // [along Y, along X]
brand_c = [pi_x0 + pi_l/2, OW/2];
brand_hole_r = (pi_fix == "insert" ? m25_insert_d : m25_selftap_d)/2;
assert(!brand_on || branding_face == "top", "Zero 2 W case: branding_face must be top");
assert(!brand_on || top_t - branding_depth >= 1.6, "Branding deboss leaves less than 1.6 mm of lid top");
assert(!brand_on || brand_dims[0] <= OW - 5, "Branding badge too wide for the lid top");
for (p = pi_holes)
    assert(!brand_on || abs(p[0] - brand_c[0]) > brand_dims[1]/2 + brand_hole_r + 1,
           "Branding badge over a Pi standoff insert hole");
// badge "up" = toward the back (-X): upright when the case hangs lens-down; reads along +Y
module brand_place() translate([brand_c[0], brand_c[1], H]) rotate([0, 0, 90]) children();
module brand_cut()   if (brand_on) brand_place() trellis_badge(branding_logo_h, branding_cap, "stack", brand_text, "deboss", branding_depth);
module brand_inlay() if (brand_on) brand_place() trellis_badge(branding_logo_h, branding_cap, "stack", brand_text, "inlay", branding_depth);

echo(str("TRELLIS CASE  outer L x W x H = ", OL, " x ", OW, " x ", H,
         " mm (+", mount_pos != "none" ? mount_pad + mount_hole_h + prong_r : 0, " mount)"));
echo(str("  lens axis z = ", lens_z, "  camera boss length = ", boss_len,
         "  Pi component face z = ", pi_zf));

// =====================================================================
//  HELPERS
// =====================================================================
module rounded_box(size, r) {
    hull() for (x = [r, size[0]-r], y = [r, size[1]-r])
        translate([x, y, 0]) cylinder(r=r, h=size[2]);
}

// rounded rectangle cut through a wall normal to Y; centred on (x,z)
module y_cut(x, z, w, h, y0, depth, r=1.5) {
    hull() for (dx = [-w/2+r, w/2-r], dz = [-h/2+r, h/2-r])
        translate([x+dx, y0, z+dz]) rotate([-90,0,0]) cylinder(r=r, h=depth);
}

// Rain-shedding vent slot through a side wall: inner opening is higher
// than the outer one (45 deg), so there is no line of sight and drips
// run outward.  45 deg slopes print without support either way up.
module vent_slot(x0, len, z0, hs, right=false) {
    yo = right ? OW + 0.1 : -0.1;               // outer face
    yi = right ? OW - wall - 0.1 : wall + 0.1;  // inner face
    hull() {
        translate([x0, yo, z0]) cube([len, 0.01, hs]);
        translate([x0, yi, z0 + wall + 0.2]) cube([len, 0.01, hs]);
    }
}

// GoPro fingers.  Plates normal to Y, centred on y = 0, bolt axis along Y.
// prof2d is a 2D profile in (u, v); this extrudes it into the prongs.
module prongs(n) {
    tot = n*prong_t + (n-1)*prong_gap;
    for (i = [0:n-1])
        translate([0, -tot/2 + i*(prong_t + prong_gap) + prong_t, 0])
            rotate([90,0,0]) linear_extrude(prong_t) children();
}

// Bottom fingers: base on z=0 plane, hanging down; flat edge at u=+r lies on
// the print bed (front face).  Small 45 deg chamfer under the round end.
module bottom_finger_2d() {
    difference() {
        hull() {
            translate([-prong_r - prong_gusset, -eps]) square([2*prong_r + prong_gusset, 0.6]);
            translate([0, -mount_hole_h]) circle(r=prong_r);
            translate([prong_r - eps, -mount_hole_h - (sqrt(2)-1)*prong_r]) square(eps);
        }
        translate([0, -mount_hole_h]) circle(d=mount_hole_d);
    }
}

// Back fingers: base on the back wall (u = outward distance), v = up.
// Upper edge is a 45 deg gusset (it faces down when the lid prints top-down).
module back_finger_2d() {
    difference() {
        hull() {
            translate([-0.6, -prong_r]) square([0.6, prong_r + mount_hole_h + sqrt(2)*prong_r]);
            translate([mount_hole_h, 0]) circle(r=prong_r);
        }
        translate([mount_hole_h, 0]) circle(d=mount_hole_d);
    }
}

// ---- mount strength details ----
// Concave root fillets (radius f) on both faces of every finger, for prongs(n)
// whose base lies in the local plane z = 0 with the fingers toward -z.
// children() = the finger 2D profile in that frame (u -> x, v -> z, v < 0);
// the fillets are clipped to it, so their ends follow the finger outline.
module prong_root_fillets(n, f) {
    tot = n*prong_t + (n-1)*prong_gap;
    if (f > 0) intersection() {
        for (i = [0:n-1], s = [0, 1])
            translate([0, -tot/2 + i*(prong_t + prong_gap) + s*prong_t, 0])
                mirror([0, s, 0])                                   // s=0: fillet on the -y face, s=1: +y face
                    translate([-50, 0, 0]) rotate([90, 0, 90]) linear_extrude(100)   // 2D (y, z) along x
                        translate([-f, -f]) difference() { square(f + eps); circle(r=f); }
        translate([0, 50, 0]) rotate([90, 0, 0]) linear_extrude(100) children();
    }
}
// Back-finger profile turned into the prong_root_fillets() frame
module back_finger_2d_c() rotate(180) mirror([1, -1]) back_finger_2d();

// Doubler pad: flat outer face a x b at distance t from the base plane z = 0
// (pad toward -z), every edge chamfered 45 deg so it grows out of the wall.
// edges = [-a, +a, -b, +b]: true = chamfer that edge (false = flush, e.g. at the front face)
module doubler(a, b, t, edges=[true, true, true, true]) {
    if (t > 0) hull() {
        translate([0, 0, -t]) cube([a, b, t]);
        translate([edges[0] ? -t : 0, edges[2] ? -t : 0, -eps])
            cube([a + (edges[0] ? t : 0) + (edges[1] ? t : 0), b + (edges[2] ? t : 0) + (edges[3] ? t : 0), 2*eps]);
    }
}

// Bed-side (x = mnt_front) 45 deg chamfer of c on everything below z = 0 (elephant foot):
// the slab x in [mnt_front-c, mnt_front] is rebuilt from the section just behind it, inset in
// 0.2 mm layer steps.  z >= 0 (the floor/front wall outline) is left alone.
module ef_front(c, w) {
    n = max(1, round(c/0.2));
    difference() { children(); translate([mnt_front - c, -200, -50]) cube([c + 1, 400, 50 + 3*eps]); }
    if (c > 0) intersection() {
        children();
        for (i = [0:n-1])
            translate([mnt_front - (i+1)*c/n, 0, 0]) rotate([0, 90, 0]) linear_extrude(c/n + (i > 0 ? eps : 0))
                intersection() {   // 2D frame: (a, b) = (-z, y)
                    offset(delta=-(c - i*c/n)) union() {
                        projection(cut=true) translate([0, 0, -(mnt_front - c - 0.05)]) rotate([0, -90, 0]) children();
                        translate([-5, mnt_y - w/2]) square([5 + eps, w]);   // keep the joint to the floor square
                    }
                    translate([-2*eps, -200]) square([100, 400]);
                }
    }
}

// Bottom mount: pad + fingers + fillets, clipped flush with the front face, bed edges chamfered
module bottom_mount() {
    wb = pad_w + 2*mount_pad;
    ef_front(ef_chamfer, wb) intersection() {
        translate([mnt_front - 200, -200, -60]) cube([200, 400, 60 + eps]);
        union() {
            translate([mnt_front - bpad_l, mnt_y - pad_w/2, eps]) doubler(bpad_l, pad_w, mount_pad + eps, [true, false, true, true]);
            translate([mnt_front - prong_r + 0.3, mnt_y, -mount_pad + eps]) {   // 0.3 proud, clipped
                prongs(mount_prongs) bottom_finger_2d();
                prong_root_fillets(mount_prongs, prong_fillet) bottom_finger_2d();
            }
        }
    }
}

// Back mount (lid): pad + fingers + fillets, or the 1/4"-20 nut boss
module back_mount() {
    translate([0, mnt_y, 0]) rotate([0, 90, 0]) translate([-bpad_z[1], -pad_w/2, eps])   // base plane = back face x = 0
        doubler(bpad_z[1] - bpad_z[0], pad_w, mount_pad + eps);
    if (mount_pos == "back")
        translate([-mount_pad + eps, mnt_y, bmz]) {
            prongs(mount_prongs) mirror([1,0]) back_finger_2d();
            rotate([0, 90, 0]) prong_root_fillets(mount_prongs, prong_fillet) back_finger_2d_c();
        }
}

// =====================================================================
//  BODY  (floor + front wall + camera bosses + bottom mount)
// =====================================================================
module body() {
    fy0 = wall + tol;  fy1 = OW - wall - tol;
    ap_min = nose_d/2 + 0.5;                    // AF barrel clearance
    pocket_r = window_d/2 + 0.2;
    ap_out = window ? pocket_r - 0.8 : ap_min + 2.0;
    cam_hd = cam_fix == "insert" ? m2_insert_d : m2_selftap_d;
    cam_hdep = cam_fix == "insert" ? m2_insert_depth : boss_len + 1.5;
    boss_d = cam_fix == "insert" ? 5.5 : 4.5;
    difference() {
        union() {
            // floor plate (fits inside the lid walls)
            translate([fy0, fy0, 0]) cube([OL - fy0, fy1 - fy0, floor_t]);
            // front wall / camera bulkhead (fits inside lid sides, under lid top)
            translate([front_in, fy0, 0]) cube([front_t, fy1 - fy0, H - top_t - tol]);
            // camera bosses (horizontal in use, vertical when printed)
            for (c = cam_holes)
                translate([cam_xf, c[0], c[1]]) rotate([0,90,0])
                    cylinder(d=boss_d, h=boss_len + eps);
            // floor stiffening ribs (vertical fins when printed)
            for (ry = [OW/2 - 6.5, OW/2 + 6.5])
                translate([12, ry - 1, floor_t - eps]) cube([cam_xb - 1 - 12, 2, 3]);
            // GoPro fingers on the bottom, flush with the front face
            if (mount_pos == "bottom") bottom_mount();   // pad + root fillets + elephant-foot chamfer
        }
        // lens aperture: AF-barrel bore + 45 deg cone opening outward
        translate([front_in - 1, cam_yc, lens_z]) rotate([0,90,0]) cylinder(r=ap_min, h=front_t + 2);
        translate([OL - pocket_dp - (ap_out - ap_min), cam_yc, lens_z]) rotate([0,90,0])
            cylinder(r1=ap_min, r2=ap_out, h=ap_out - ap_min + eps);
        if (!window)
            translate([OL - eps, cam_yc, lens_z]) rotate([0,90,0]) cylinder(r=ap_out, h=1);
        // window pocket on the outer face
        if (window)
            translate([OL - pocket_dp, cam_yc, lens_z]) rotate([0,90,0]) cylinder(r=pocket_r, h=pocket_dp + 1);
        // camera screw holes
        for (c = cam_holes)
            translate([cam_xf - eps, c[0], c[1]]) rotate([0,90,0]) cylinder(d=cam_hd, h=cam_hdep);
        // lid screw clearance holes through the floor
        for (s = lid_screws) translate([s[0], s[1], -1]) cylinder(d=m3_clear_d, h=floor_t + 2);
        // floor vents (intake; also drain condensation)
        if (vents)
            for (vy = [OW/2 - 10, OW/2 - 2.5, OW/2 + 2.5, OW/2 + 10])
                for (vx = [13 : 10 : 55])
                    translate([vx, vy - 1, -1]) cube([8, 2, floor_t + 2]);
    }
}

// =====================================================================
//  LID  (top + back + sides, Pi standoffs, SD slot, power cutout, vents)
// =====================================================================
module lid() {
    pi_hd = pi_fix == "insert" ? m25_insert_d : m25_selftap_d;
    pi_hdep = min(pi_fix == "insert" ? m25_insert_depth : 5.5, pi_standoff_h + top_t - 0.8);
    l_hd = lid_fix == "insert" ? m3_insert_d : m3_selftap_d;
    l_hdep = min(lid_fix == "insert" ? m3_insert_depth : 7, blk_h - 0.8);
    sd_c = pmap(0, pi_sd_y);
    sd_z = pi_zf - 0.85;
    pwr = pmap(pi_pwr_x, 0);
    pwr_z = pi_zf - pi_usb_cz;
    pwr_w = 12.5;  pwr_h = 8.5;                 // plug overmold clearance
    difference() {
        union() {
            difference() {
                rounded_box([OL, OW, H], corner_r);
                translate([wall, wall, -1]) cube([OL, OW - 2*wall, ceil_z + 1]);
            }
            // Pi standoffs hanging from the ceiling
            for (p = pi_holes)
                translate([p[0], p[1], ceil_z - pi_standoff_h]) cylinder(d=pi_fix == "insert" ? 7 : 6, h=pi_standoff_h + eps);
            // lid screw blocks with 45 deg tops (print as overhang-free)
            for (bx = blk_xs, by = blk_ys)
                hull() {
                    translate([bx, by, floor_t]) cube([blk_l, blk_w, blk_h]);
                    translate([bx, by < OW/2 ? wall - eps : OW - wall, floor_t])
                        cube([blk_l, eps, blk_h + blk_w]);
                }
            // GoPro fingers on the back
            if (mount_pos == "back") back_mount();       // pad + fingers + root fillets
        }
        // Pi screw holes
        for (p = pi_holes)
            translate([p[0], p[1], ceil_z - pi_standoff_h - eps]) cylinder(d=pi_hd, h=pi_hdep);
        // lid screw holes
        for (s = lid_screws) translate([s[0], s[1], floor_t - eps]) cylinder(d=l_hd, h=l_hdep);
        // Trellis Cam badge (deboss)
        brand_cut();
        // microSD slot + thumbnail scoop on the back face
        translate([-1, sd_c[1] - 6.5, sd_z - 1.3]) cube([wall + 2, 13, 2.6]);
        hull() for (dz = [-3.2, 3.2])
            translate([-0.1, sd_c[1], sd_z + dz]) rotate([0,90,0]) scale([1, 2.2, 1]) cylinder(r=2.5, h=1.1);
        // power micro-USB with overmold clearance
        y_cut(pwr[0], pwr_z, pwr_w, pwr_h, OW - wall - 1, wall + 2);
        // side vents: low row = intake, high row = exhaust near the Pi
        if (vents)
            for (right = [false, true], z0 = [6, 11, 24, 29], vx = [13 : 9 : 50]) {
                skip = right && z0 > 20 && (vx + 7 > pwr[0] - pwr_w/2 - 2) && (vx < pwr[0] + pwr_w/2 + 2);
                if (!skip) vent_slot(vx, 7, z0, 1.8, right);
            }
    }
}

// =====================================================================
//  PLACEHOLDERS (assembly view only)
// =====================================================================
module pi_placeholder() {
    color("ForestGreen") translate([pi_x0, pi_y0, pi_zf]) cube([pi_l, pi_w, pi_t]);
    // parts on the component face (hanging down because the Pi is flipped)
    module comp(px, py, sx, sy, h, col="Silver") {
        a = pmap(px, py);
        color(col) translate([a[0] - sx/2, a[1] - sy/2, pi_zf - h]) cube([sx, sy, h]);
    }
    comp(pi_hdmi_x, 3.6, 11.2, 7.6, pi_hdmi_h);
    comp(pi_otg_x, 2.6, 8, 5.6, 2.6);
    comp(pi_pwr_x, 2.6, 8, 5.6, 2.6);
    comp(7.0, pi_sd_y, 12, 12, 1.4);
    comp(-pi_sd_protrude/2 + 1, pi_sd_y, pi_sd_protrude + 2, 11, 1.0, "Black");   // card tail
    comp(63, pi_csi_y, 4, 17, 1.2, "Black");                                      // CSI
    comp(27, 15, 15, 15, 1.3, "DimGray");                                         // RP3A0
    comp(pi_led[0], pi_led[1], 1.5, 1, 0.5, "Lime");
}

module cam_placeholder() {
    color("RoyalBlue") translate([cam_xb, cam_yc - cam_w/2, cam_zb]) cube([cam_t, cam_w, cam_h]);
    color("DimGray") translate([cam_xf, cam_yc - cam_housing/2, lens_z - cam_housing/2])
        cube([housing_dp, cam_housing, cam_housing]);
    color("Black") translate([cam_xf + housing_dp, cam_yc, lens_z]) rotate([0,90,0])
        cylinder(d=nose_d - 0.5, h=lens_len - housing_dp);
    color("Beige") translate([cam_xb - cam_conn_t, cam_yc - cam_conn_w/2, cam_zt - cam_conn_h])
        cube([cam_conn_t, cam_conn_w, cam_conn_h]);
}

module ribbon(w=13, t=0.3) {
    color("Orange") {
        translate([pi_x0 + pi_l - 3, cam_yc - w/2, cable_z - t/2])
            cube([x_v - cable_r - (pi_x0 + pi_l - 3), w, t]);
        translate([x_v - cable_r, cam_yc, cable_z - cable_r]) rotate([90,0,0])
            rotate_extrude(angle=90) translate([cable_r - t/2, -w/2]) square([t, w]);
        translate([x_v - t/2, cam_yc - w/2, cam_zt - 3]) cube([t, w, cable_z - cable_r - cam_zt + 3]);
    }
}

module cut() {   // assembly cutaway at the lens axis
    if (cutaway) difference() { children(); translate([-50, cam_yc - 100, -50]) cube([300, 100, 200]); }
    else children();
}

// =====================================================================
//  OUTPUT
// =====================================================================
if (part == "body") {
    if (print_orient) translate([0, 0, OL]) rotate([0, 90, 0]) body();   // front face on bed
    else body();
} else if (part == "lid") {
    if (print_orient) translate([0, OW, H]) rotate([180, 0, 0]) lid(); // top on bed
    else lid();
} else if (part == "inlay") {
    if (print_orient) translate([0, OW, H]) rotate([180, 0, 0]) brand_inlay();   // same placement as the lid
    else brand_inlay();
} else {
    cut() color("LightGray") body();
    translate([0, 0, explode]) {
        cut() color("SteelBlue", explode > 0 ? 1 : 0.35) lid();
        pi_placeholder();
        if (with_header_rtc) {
            hd0 = pmap(8.37 - 1.27, pi_w - 3.5 + 2.54);
            color("Black") translate([hd0[0], hd0[1], pi_zf - header_h]) cube([50.8, 5.08, header_h]);
            color("Purple", 0.8) translate(rtc_box[0]) cube(rtc_box[1]);
        }
        if (show_keepout)
            color("Red", 0.25) translate([ko_x[0], ko_y[0], pi_zf - 4]) cube([ko_x[1] - ko_x[0], ko_y[1] - ko_y[0] - wall, 9]);
    }
    cam_placeholder();
    if (explode == 0) ribbon();
}
