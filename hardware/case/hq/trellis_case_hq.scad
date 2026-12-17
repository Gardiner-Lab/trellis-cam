// =====================================================================
//  Trellis Cam -- HQ CAMERA VARIANT of the parametric 3D-printable case
//  Raspberry Pi 5  +  Raspberry Pi High Quality Camera (IMX477, CS mount)
//  + C/CS-mount varifocal lens (e.g. 2.8-12 mm CCTV-style zoom lens)
//  GoPro-style 2/3-prong mount or 1/4"-20 nut.  OpenSCAD 2021.01+.  mm.
// ---------------------------------------------------------------------
//  Copied from ../trellis_case.scad and adapted (that file has top-level
//  output code and a CM3-specific derived layout, so it can't be reused
//  with use<>/include<> cleanly).  Everything about the Pi 5 (standoffs,
//  microSD slot, button, LED, USB-C, RTC ring, vents, cooling, antenna
//  keep-out) is unchanged.  What is different:
//
//   * CAMERA: the 38 x 38 HQ board sits on 4 tall bosses (30 x 30 pattern)
//     on the INSIDE of the front wall, connector edge UP (rotated 180 deg,
//     as the FIRST CM3 design -> set hflip = vflip = true).  UNVERIFIED: the
//     CM3 build showed a same-side cable delivers the connector edge DOWN;
//     see README before printing.  The bosses are as
//     tall as the aluminium lens mount's tabs (10.6 mm), so the whole mount
//     incl. the tripod tab stays inside and only the knurled back-focus
//     ring + the lens come out through a round hole in the front wall.
//     In use the front faces DOWN, so the lens' weight pushes the PCB onto
//     the bosses (compression); the screws only locate.
//     Stiffening: D-cut bosses tied together by two full-height side fences
//     (also lateral locators for the PCB) and two gussets to the floor.
//   * Lid has a FRONT LIP FRAME (sides + top) in front of the body's front
//     wall, so the camera/lens load goes front wall -> lid -> mount, not
//     through the screws.
//   * The case is 8.5 mm wider on the USB-C side (the HQ board overhangs
//     the Pi's USB-C edge by 10.65 mm when centred on the MIPI connector).
//   * Lid screws: still 3x M3, but the front USB-side one could not stay a
//     floor screw (its block collides with the HQ board's lower corner): it
//     is now HORIZONTAL, through the USB-side wall into an insert in the
//     body's fence foot.  The other two are unchanged (front GPIO-side and
//     back USB-side, from under the floor).
//   * Mount: default BACK (faces UP when the lens looks down), bolt placed
//     at the estimated centre of mass so the case hangs plumb with no
//     torque on the GoPro joint.  Options: bottom fingers, 1/4"-20 nut
//     boss on the back, none.  Optional internal anchor that bolts the HQ
//     mount's own 1/4"-20 tripod thread to the front wall.
//   * Extra printable parts: "hood" (flared push-on lens hood, no
//     vignetting down to hood_f) and "collar" (split clamp ring).
//
//  Coordinates (assembled, horizontal like the main case): X = toward the
//  lens (front), Y = across, Z = up.  Origin = back-left-bottom outer
//  corner.  In use the case is turned so +X points DOWN at the tray.
//  Pi coords: bx from the microSD edge (0..85), by from the USB-C edge.
//  HQ coords: u = distance in front of the HQ PCB front face.
// =====================================================================

/* [Output] */
part = "assembly";          // [body, lid, assembly, section, hood, collar, inlay]  inlay = two-colour branding insert (print with the lid)
print_orient = true;        // rotate parts into print orientation for STL export
show_keepout = true;        // assembly: show assumed Wi-Fi antenna keep-out zone
show_lens = true;           // assembly: show the lens placeholder
show_hood = false;          // assembly: show the hood on the lens
explode = 0;                // assembly: lift the lid by this many mm
cutaway = false;            // assembly: cut at the lens axis (removes the USB-C side)
xray = false;               // assembly: translucent shells
in_use_view = false;        // assembly: turn it the way it hangs (lens DOWN, back mount UP)

/* [HQ camera + lens] */
cam_fix = "through";        // [through, insert]  through = M2.5x16 from the front face + nuts behind the PCB; insert = M2.5 heat-set inserts in the bosses, M2.5x6 from behind
cam_screw_l = 16;           // through: screw length; the head counterbore depth is set so the nut fully engages and the tip stays clear of the heatsink
lens_preset = "cs_30x39";   // [cs_30x39, c_33x43, c_45x59, custom]
// custom lens (used when lens_preset = "custom")
lens_custom_mount = "CS";   // [CS, C]  C-mount lenses need the 5 mm C-CS adapter (ships fitted to the HQ camera)
lens_custom_d = 35;         // largest barrel OD (rings), mm
lens_custom_len = 50;       // flange -> front, mm
lens_custom_mass = 90;      // g
ts_len = 9;                 // thumbscrew protrusion beyond the barrel (assembly view only)
mipi_port = "eth";          // [eth, hdmi]  hdmi = the lower CAM/DISP port: too low for the 38 mm HQ board (assert)
cable_len = 38;             // 22-pin -> 15-pin same-side ribbon length you will use (checked, not modelled)
tripod_anchor = false;      // printed bracket + 1/4"-20 screw into the HQ mount's tripod thread (see README)
anchor_gap = 0.5;           // bracket -> tripod tab end gap (shim it, see README)

/* [Pi] */
pi_fix = "insert";          // [selftap, insert]
pi_standoff_h = 8;

/* [Cooling] */
cooling = "passive";        // [passive, active]
hs_h = 10;
ac_h = 11;
cool_clear_passive = 1.0;   // heatsink top -> HQ connector back
cool_clear_active = 3.0;    // Active Cooler top -> HQ connector back (the HQ board shades part of the fan)

/* [Access] */
pwr_button = "pin";         // [pin, flex, none]
led_window = true;
usb_a_cutout = false;
rtc_battery = true;

/* [Lid screws] */
lid_fix = "insert";         // [selftap, insert]

/* [Mount] */
mount_pos = "back";         // [back, bottom, quarter20, none]
mount_prongs = 2;           // [2, 3]
prong_t = 3.0;
prong_gap = 3.2;
prong_r = 7.5;
mount_hole_d = 5.2;
mount_hole_h = 13;          // bolt axis distance from the pad surface
mount_pad = 2.5;            // doubler pad under the fingers / nut boss, 45 deg chamfered edges (0 = off)
prong_end_fillet = 2;       // lower root-corner fillet of the back fingers (FEA: needed for twist/side knock)
prong_fillet = 1.2;         // concave root fillet on both faces of every finger (<= mount_hole_h - prong_r - 0.3)
prong_gusset = 3;           // bottom mount: in-plane gusset behind the fingers' back edge
ef_chamfer = 0.4;           // bottom mount: 45 deg chamfer on the bed-side edges of fingers + pad (elephant foot)
back_mount_z = -1;          // back mount bolt height; -1 = estimated centre of mass (hangs plumb)

/* [Hood + collar (separate parts)] */
hood_len = 12;              // flared section length
hood_f = 2.8;               // shortest focal length you will use: flare angle is set so it never vignettes
hood_grip = 8;              // push-on sleeve length over the lens front
hood_t = 1.6;
collar_w = 10;              // clamp collar width
collar_clear = 0.0;         // collar ID = lens OD + this (0 = slight clamp after tightening)

/* [Branding] */
branding = "logo+text";     // [logo+text, logo, none]  Trellis Cam badge on the lid top (see ../branding/branding.scad)
branding_face = "top";      // [top]  the lid top faces sideways when the case hangs lens-down (same as the main case)
branding_depth = 0.4;       // deboss depth: 2 layers; top_t - depth >= 1.6 mm (the USB stack is 0.7 mm under the top)
branding_logo_h = 28;       // logo height (mm); >= 28 keeps every line >= 0.8 mm and gap >= 0.6 mm
branding_cap = 6;           // wordmark cap height (mm)

/* [Shell & fit] */
tol = 0.25;
wall = 2.0;
top_t = 2.0;
floor_t = 2.0;
front_t = 4.0;              // body front wall (thicker than main: carries the lens)
lip_t = 1.2;                // lid front lip frame thickness (0 = no lip)
lip_w = 2.0;                // lip overlap onto the front wall edges
corner_r = 2.0;
vents = true;

/* [Hidden] */
use <../branding/branding.scad>
$fn = 48;
eps = 0.01;

// ---------------------------------------------------------------------
//  Fastener hole sizes (ruthex inserts, as main case)
// ---------------------------------------------------------------------
m25_selftap_d = 2.2;   m25_insert_d = 4.0;   m25_insert_depth = 6.7;
m3_selftap_d  = 2.6;   m3_insert_d  = 4.0;   m3_insert_depth  = 6.7;
m3_clear_d    = 3.4;
m25_clear_d   = 2.9;   m25_head_d = 5.8;                        // pan/cheese head counterbore
m25_nut_t     = 2.0;                                           // DIN 934 / ISO 4032 M2.5 nut
q20_nut_af = 11.11;  q20_nut_t = 5.56;  q20_clear_d = 6.6;    // 1/4"-20 hex nut (7/16" AF, 7/32")

// ---------------------------------------------------------------------
//  Raspberry Pi 5 (unchanged from ../trellis_case.scad; see its notes)
// ---------------------------------------------------------------------
pi_l = 85;  pi_w = 56;
pi_holes_b = [[3.5, 3.5], [61.5, 3.5], [3.5, 52.5], [61.5, 52.5]];
pi_hole_d = 2.7;
pi_t = 1.6;
pi_back_h = 3.0;
usbc_x = 11.2;
hdmi_x = [25.8, 39.2];
usbc_h = 3.2;  hdmi_h = 3.4;
usbc_cz = 1.6;
usbc_over = 1.4;  hdmi_over = 1.6;
mipi_bx = [48.8, 55.0];
mipi_by = [0.6, 16.1];
mipi_cy = 8.35;
mipi_h = 4.1;
bat_b = [19.0, 4.8];
uart_b = [32.4, 3.9];
btn_by = 18.4;
led_by = 13.3;
btn_cz = 1.75;
btn_protrude = 0.6;
sd_by = 29.2;
sd_protrude = 2.5;
sd_cx = 0.9;
eth_h = 16.0;
stack_bx = [66, 88];
usb3_by = 29.1;  usb2_by = 47;  eth_by = 10.2;
usb_up_cz = 11.9;
gpio_b = [7.0, 50.2, 57.8, 55.3];
poe_b = [59.1, 6.9, 64.0, 11.9];
fan_b = [65.3, 40.3, 69.7, 47.8];
pcie_b = [1.0, 24.6, 4.4, 35.3];
ac_b = [0.5, 6.8, 64.0, 49.3];
ac_fan_b = [27.4, 18.2, 57.4, 48.2];
hs_b = [6.0, 6.0, 46.0, 46.0];
ant_b = [0.0, 34.0, 9.0, 50.0];

// ---------------------------------------------------------------------
//  Raspberry Pi HQ Camera, CS-mount version.  Source: official drawing
//  RP-008200-DS-1 (= product brief RP-008202-DS p.4).  "u" = distance in
//  front of the PCB front face.  VERIFIED = a dimension on the drawing;
//  scaled = measured off the drawing; ASSUMED = not on the drawing.
// ---------------------------------------------------------------------
hq_w = 38;                            // VERIFIED 38 x 38
hq_t = 1.4;                           // VERIFIED (1.4 label)
hq_hole = 15;                         // VERIFIED holes 4 mm from edges -> 30 x 30, centred on the lens axis
hq_hole_d = 2.5;                      // VERIFIED (M2.5 is a snug fit)
hq_tab_f = 12.04 - hq_t;              // VERIFIED 12.04 = tab front faces -> PCB back (10.64; the 10.35 label gives 10.35, use the larger)
hq_tripod_u = [hq_tab_f - 7.62, hq_tab_f];   // VERIFIED 7.62 tripod block depth
hq_lock_u = [hq_tab_f - 5.02, hq_tab_f];     // VERIFIED 5.02 back-focus lock clamp depth
hq_tripod_end = 13.97;                // VERIFIED width of the tripod tab end
hq_tripod_len = 11.5;                 // scaled: tab end beyond the PCB edge
hq_lock_w = 10.16;                    // VERIFIED
hq_lock_len = 2.7;                    // scaled: lock clamp beyond the opposite PCB edge
hq_ring_d = 36;                       // VERIFIED knurled back-focus ring OD
hq_ring_u = [18.58 - hq_t - 5.8, 18.58 - hq_t];   // VERIFIED 18.58 overall (ring fully in), 5.8 ring width
hq_body_d = 36;                       // ASSUMED: mount body behind the ring fits inside the ring OD
hq_conn_t = 2.75;  hq_conn_h = 5.71;  // VERIFIED FPC connector depth / height (on the tripod-tab edge, back side)
hq_conn_w = 21;                       // ASSUMED connector width (15-pin, 1 mm pitch)
hq_fpc_off = 1.5;                     // ASSUMED FPC plane behind the PCB back face
hq_back_h = 1.5;                      // ASSUMED other back-side parts
hq_mass = 30;                         // ASSUMED g (not published)
sensor_half_diag = 7.9/2;             // VERIFIED 7.9 mm diagonal (product brief)

// lens presets: [name, mount, OD, length (flange -> front), mass g]
lens_db = [
    ["cs_30x39", "CS", 30.2, 38.9, 53],    // Pimoroni / The Pi Hut "wide angle 2.8-12mm lens for the HQ camera" (CS, no adapter)
    ["c_33x43",  "C",  33.0, 43.0, 67.5],  // Arducam LN048-class varifocal (C + adapter)
    ["c_45x59",  "C",  44.5, 58.5, 140]];  // Arducam LN049 2.8-12 mm C-mount (C + adapter)
function lens_row(n) = [for (r = lens_db) if (r[0] == n) r][0];
L = lens_preset == "custom" ? ["custom", lens_custom_mount, lens_custom_d, lens_custom_len, lens_custom_mass] : lens_row(lens_preset);
lens_mount = L[1];  lens_d = L[2];  lens_len = L[3];
lens_adapter = lens_mount == "C" ? 5.0 : 0;   // C-CS adapter, VERIFIED C (17.526) - CS (12.526) flange distance
lens_mass = L[4] + (lens_mount == "C" ? 5 : 0);

// ---------------------------------------------------------------------
//  Ribbon cable routing (as main)
// ---------------------------------------------------------------------
cable_straight_pi = 1.5;
cable_straight_cam = 2.0;
fpc_in_pi = 3.5;  fpc_in_cam = 4.0;

// =====================================================================
//  DERIVED LAYOUT
// =====================================================================
sd_gap = 1.0;
side_gap = 1.0;
fence_gap = 0.5;  fence_t = 2.0;                       // PCB edge -> side fence, fence thickness
ring_clear = 0.75;                                     // radial clearance round the back-focus ring
tab_clear = 0.5;
usb_gap = (hq_w/2 - mipi_cy) + fence_gap + fence_t + tol + 0.1;   // USB-C edge -> side wall
y_usb = wall + side_gap + pi_w;
OW = y_usb + usb_gap + wall;
pi_z0 = floor_t + sd_gap;
pcb_back = wall + pi_standoff_h;
pcb_front = pcb_back + pi_t;
function pmap(bx, by) = [y_usb - by, pi_z0 + bx];

cool_h = cooling == "active" ? ac_h : hs_h;
cool_clear = cooling == "active" ? cool_clear_active : cool_clear_passive;
cam_conn_back = pcb_front + cool_h + cool_clear;
cam_xb = cam_conn_back + hq_conn_t;                    // HQ PCB back face
cam_xf = cam_xb + hq_t;                                // HQ PCB front face (u = 0)
x_v = cam_xb - hq_fpc_off;
mipi_top = pcb_front + mipi_h;
cable_r = x_v - mipi_top - cable_straight_pi;
mipi_sel = mipi_port == "hdmi" ? mipi_bx[0] : mipi_bx[1];
z_conn = pi_z0 + mipi_sel;
cam_zt = z_conn - cable_r - cable_straight_cam;        // HQ connector edge (top)
cam_zb = cam_zt - hq_w;
cam_yc = y_usb - mipi_cy;
lens_z = cam_zt - hq_w/2;                              // lens axis (VERIFIED centred on the PCB)
front_in = cam_xf + hq_tab_f + tab_clear;              // front wall inner face
boss_len = front_in - cam_xf;
front_out = front_in + front_t;                        // body front face
OL = front_out + (lip_t > 0 ? tol + lip_t : 0);        // outer depth (lid lip frame face)
ceil_z = pi_z0 + stack_bx[1] + 0.7;
H = ceil_z + top_t;
cable_path = fpc_in_pi + cable_straight_pi + PI/2*cable_r + cable_straight_cam + fpc_in_cam;
ring_out_u = hq_ring_u[1] - (front_out - cam_xf);
cam_seat_x = cam_xb - m25_nut_t - 0.6 + cam_screw_l;   // through: screw head seat (tip 0.6 past the nut)
cam_cb = front_out - cam_seat_x;                       // counterbore depth      // back-focus ring sticks out of the front face by this

pi_holes = [for (h = pi_holes_b) pmap(h[0], h[1])];
cam_holes = [for (dy = [-hq_hole, hq_hole], dz = [-hq_hole, hq_hole]) [cam_yc + dy, lens_z + dz]];
boss_d = 8;

sd_xy  = [pcb_back - sd_cx, pmap(0, sd_by)[0]];
btn_xy = [pcb_front + btn_cz, pmap(0, btn_by)[0]];
led_xy = [pcb_front + 0.8, pmap(0, led_by)[0]];

usbc_c = [pcb_front + usbc_cz, pmap(usbc_x, 0)[1]];
usbc_cut = [8.5, 13.5];
usbc_reach = OW - (y_usb + usbc_over);                 // socket face -> outer wall: plug overmold must be longer

// Lid screws.  Vertical (from under the floor): front GPIO-side + back
// USB-side, as main.  Front USB-side: horizontal through the side wall.
blk_l = 8;  blk_w = 7;  blk_h = 8;
bblk_l = pi_standoff_h - 1.5;
fblk_x = front_in - tol - blk_l;
lid_screws = [[fblk_x + blk_l/2, wall + blk_w/2],
              [wall + bblk_l/2,  OW - wall - blk_w/2]];
ss_x = (cam_xf + 0.3 + front_in) / 2;                  // side screw [x, z]
ss_boss_d = 8;  ss_boss_l = 9;
ss_z = min(floor_t + 4.5, cam_zb - 0.5 - ss_boss_d/2);   // drops lower when the camera sits lower (active cooling)

bat_d = 20;  bat_t = 2.5;
bat_c = [wall + 1 + bat_d/2 + 0.5, pmap(30, 0)[1]];

// ---- centre of mass estimate (for the back mount position) ----
pi_mass = 46 + (cooling == "active" ? 25 : 12);         // ASSUMED (board + heatsink/cooler)
case_mass = 100;                                       // ASSUMED PETG body + lid + screws
pi_cm = pmap(42.5, 28);
m_tot = pi_mass + case_mass + hq_mass + lens_mass;
com_y = (pi_mass*pi_cm[0] + case_mass*OW/2 + (hq_mass + lens_mass)*cam_yc) / m_tot;
com_z = (pi_mass*pi_cm[1] + case_mass*H/2  + (hq_mass + lens_mass)*lens_z) / m_tot;

prong_tot = mount_prongs*prong_t + (mount_prongs-1)*prong_gap;
mnt_y = min(max(com_y, prong_tot/2 + 6), OW - prong_tot/2 - 6);
bmz = back_mount_z < 0 ? com_z : back_mount_z;
back_pad = (mount_pos == "back" || mount_pos == "quarter20") ? mount_pad : 0;
q20_boss_l = 8;  q20_boss_d = 20;
mnt_front = front_out;                                                    // bottom-mount front face
pad_w = mount_pos == "quarter20" ? q20_boss_d + 4 : prong_tot + 2*prong_fillet + 6;   // pad flat face across Y
bpad_l = 2*prong_r + prong_gusset + 3;                                    // bottom pad flat face along X
bpad_z = mount_pos == "quarter20" ? [bmz - q20_boss_d/2 - 2, bmz + q20_boss_d/2 + 2]
       : [bmz - prong_r - 2, bmz + mount_hole_h + sqrt(2)*prong_r + 2];   // back pad flat face z range
mount_p = mount_pos == "bottom"    ? [front_out - prong_r, mnt_y, -mount_pad - mount_hole_h]
        : mount_pos == "back"      ? [-back_pad - mount_hole_h, mnt_y, bmz]
        : mount_pos == "quarter20" ? [-back_pad - q20_boss_l, mnt_y, bmz] : [-100, -100, -100];

// tripod anchor bracket
anc_t = 6;
anc_z0 = cam_zt + hq_tripod_len + anchor_gap;
anc_x = cam_xf + (hq_tripod_u[0] + hq_tripod_u[1])/2;

// ---- Wi-Fi antenna keep-out ----
ko_p0 = pmap(ant_b[0], ant_b[3]);  ko_p1 = pmap(ant_b[2], ant_b[1]);
ko_y = [ko_p0[0], ko_p1[0]];  ko_z = [ko_p0[1], ko_p1[1]];
function in_ko(p, m=3) = p[1] > ko_y[0]-m && p[1] < ko_y[1]+m && p[2] > ko_z[0]-m && p[2] < ko_z[1]+m;
metal = concat([for (s = lid_screws) [s[0], s[1], floor_t + blk_h/2]], [[ss_x, OW, ss_z]], [mount_p],
               [for (c = cam_holes) [cam_xf, c[0], c[1]]],
               tripod_anchor ? [[anc_x, cam_yc, anc_z0]] : []);
for (p = metal) assert(!in_ko(p), str("Fastener inside Wi-Fi keep-out at ", p));

// ---- sanity checks ----
assert(lens_row(lens_preset) != undef || lens_preset == "custom", "unknown lens_preset");
assert(cable_r >= 3, str("Ribbon bend too tight: r = ", cable_r));
assert(cable_len >= cable_path - 1, str("cable_len too short; path needs ", cable_path, " mm"));
assert(cable_len <= cable_path + 40, str("cable_len leaves ", cable_len - cable_path, " mm slack: too much to fold in"));
assert(cam_zb - hq_lock_len - tab_clear > floor_t + 1, "HQ lock clamp hits the floor (mipi_port = \"hdmi\" puts the camera too low: use \"eth\")");
assert(ss_z - m3_insert_d/2 >= 0.8, "No room for the side screw under the HQ board");
assert(cam_zt + hq_tripod_len + 1 < ceil_z - 5, "Tripod tab hits the lid rib");
assert(!tripod_anchor || anc_z0 + anc_t + 8 + 6 < ceil_z - 5, "Tripod anchor screw head hits the lid rib");
assert(pcb_front + eth_h + 0.5 < cam_xf + hq_tripod_u[0] || cam_zt + hq_tripod_len + 1 < pi_z0 + stack_bx[0],
       "Tripod tab hits the USB/Ethernet stack");
assert(pcb_front + eth_h + 1 < front_in, "USB/Ethernet stack hits the front wall");
assert(lens_z - hq_ring_d/2 - ring_clear > floor_t + 1, "Lens ring hole cuts the floor");
assert(cam_yc + hq_w/2 + fence_gap + fence_t <= OW - wall - tol + 0.01, "Side fence outside the body");
assert(pi_standoff_h - 0.5 >= pi_back_h + 0.5, "pi_standoff_h too small for back-side parts");
assert(pi_standoff_h + wall - 0.8 >= (pi_fix == "insert" ? m25_insert_depth : 5.5), "Pi standoff too short for insert depth");
assert(blk_h - 0.8 >= m3_insert_depth, "Lid screw block too short for M3 insert");
assert(ss_boss_l - 0.8 >= m3_insert_depth, "Side screw boss too short for M3 insert");
assert(cam_fix != "insert" || boss_len - 1 >= m25_insert_depth, "Camera boss too short for M2.5 insert");
assert(cam_fix != "through" || (cam_cb >= 0.5 && cam_cb <= front_t - 0.5), str("cam_screw_l does not suit the wall: counterbore ", cam_cb));
assert(cam_fix != "through" || cam_seat_x - cam_screw_l >= pcb_front + cool_h + 0.5, "Camera screw tips hit the heatsink/cooler envelope");
assert(wall + bblk_l < usbc_c[0] - usbc_cut[0]/2 - 0.3, "Back screw block blocks the USB-C plug");
assert(norm([lid_screws[1][1] - pi_holes[0][0], 0]) >= m3_insert_d/2 + m25_insert_d/2 + 0.8, "Back M3 insert hits the Pi standoff insert");
assert(ss_x - ss_boss_d/2 > usbc_c[0] + usbc_cut[0]/2 + 1, "Side screw boss hits the USB-C plug");
assert(!rtc_battery || cam_yc + hq_conn_w/2 < OW - wall - bat_t - 0.5, "RTC battery hits the HQ connector");
// battery sits on the wall beyond the HQ board's edge (y) and behind the fence (x)
assert(!rtc_battery || bat_c[0] + bat_d/2 + 0.5 < cam_xb - hq_back_h || OW - wall - bat_t > cam_yc + hq_w/2 + 0.3, "RTC battery hits the HQ board");
assert(!rtc_battery || bat_c[0] + bat_d/2 + 0.5 < cam_xb + 0.4, "RTC battery hits the side fence");
assert(!rtc_battery || y_usb + hdmi_over + 0.5 < OW - wall - bat_t, "RTC battery hits the micro-HDMI sockets");
assert(!rtc_battery || bat_c[1] - bat_d/2 > usbc_c[1] + usbc_cut[1]/2 + 1, "RTC battery overlaps the USB-C cutout");
assert(fblk_x + blk_l < front_in && wall + blk_w + 1 < cam_yc - hq_w/2 - fence_gap - fence_t, "Front GPIO block hits the camera fence");
assert(bmz + mount_hole_h + sqrt(2)*prong_r < H || mount_pos != "back", "Back mount sticks out above the top");
assert(prong_fillet >= 0 && prong_fillet <= mount_hole_h - prong_r - 0.3,
       "prong_fillet too big: the mating GoPro fingers' round ends would hit it");
assert(2*prong_fillet <= prong_gap - 0.6, "prong_fillet leaves no gap between the fingers");
assert(mount_pad >= 0 && ef_chamfer >= 0 && ef_chamfer <= 0.8, "mount_pad / ef_chamfer out of range");
assert(mount_pos != "back" && mount_pos != "quarter20" || (bpad_z[0] - mount_pad > 0 && bpad_z[1] + mount_pad < H),
       "Back pad sticks out past the lid");

// ---- branding (lid top, deboss; see ../branding/branding.scad) ----
brand_on = branding != "none";
brand_text = branding == "logo+text";
brand_dims = trellis_badge_dims(branding_logo_h, branding_cap, "row", brand_text);   // [along Y, along X]
brand_c = [OL/2, OW/2];
assert(!brand_on || branding_face == "top", "HQ case: branding_face must be top");
assert(!brand_on || top_t - branding_depth >= 1.6, "Branding deboss leaves less than 1.6 mm of lid top");
assert(!brand_on || brand_dims[1] <= OL - 5 && brand_dims[0] <= OW - 5, "Branding badge too big for the lid top");
assert(!brand_on || !usb_a_cutout, "usb_a_cutout opens the lid top under the badge: set branding=\"none\"");
// badge "up" = toward the back (-X): upright when the case hangs lens-down; reads along +Y
module brand_place() translate([brand_c[0], brand_c[1], H]) rotate([0, 0, 90]) children();
module brand_cut()   if (brand_on) brand_place() trellis_badge(branding_logo_h, branding_cap, "row", brand_text, "deboss", branding_depth);
module brand_inlay() if (brand_on) brand_place() trellis_badge(branding_logo_h, branding_cap, "row", brand_text, "inlay", branding_depth);

echo(str("TRELLIS CASE HQ (Pi 5 + HQ Camera)  outer D x W x H = ", OL, " x ", OW, " x ", H,
         "  (+", mount_pos == "back" ? back_pad + mount_hole_h + prong_r : mount_pos == "quarter20" ? back_pad + q20_boss_l
               : mount_pos == "bottom" ? mount_pad + mount_hole_h + prong_r : 0, " mount)"));
echo(str("  lens axis y,z = ", cam_yc, ", ", lens_z, "  HQ PCB front x = ", cam_xf, "  boss length = ", boss_len,
         "  back-focus ring proud of body face = ", ring_out_u, " (", ring_out_u - (OL - front_out), " past the lip)"));
echo(str("  ribbon bend r = ", cable_r, "  path = ", cable_path, " mm  (slack with ", cable_len, " mm cable: ", cable_len - cable_path, ")"));
echo(str("  lens ", L[0], " ", lens_mount, " OD ", lens_d, " x ", lens_len, " (+", lens_adapter, " adapter), ", lens_mass,
         " g;  total ~", m_tot, " g;  CoM y,z = ", com_y, ", ", com_z, ";  mount y,z = ", mnt_y, ", ", bmz));
echo(str("  camera screws: ", cam_fix == "through" ? str("M2.5x", cam_screw_l, " + nut, counterbore ", cam_cb, " deep, tip at x=", cam_seat_x - cam_screw_l) : "inserts + M2.5x6"));
echo(str("  USB-C socket face -> outer wall = ", usbc_reach, " mm (plug overmold must be longer)"));

// =====================================================================
//  HELPERS
// =====================================================================
module rounded_box(size, r) {
    hull() for (x = [r, size[0]-r], y = [r, size[1]-r])
        translate([x, y, 0]) cylinder(r=r, h=size[2]);
}
module y_cut(x, z, w, h, y0, depth, r=1.5) {
    hull() for (dx = [-w/2+r, w/2-r], dz = [-h/2+r, h/2-r])
        translate([x+dx, y0, z+dz]) rotate([-90,0,0]) cylinder(r=r, h=depth);
}
// 2D teardrop with its point along the 2D vector v
module tear2d(d, v) hull() { circle(d=d); translate(v*d/2*sqrt(2)) square(eps, center=true); }
// Teardrop cylinders along +X / +Y / +Z from the origin; p = case direction of the point.
// Solid bosses: point toward the print bed.  Holes: point toward print-up.
module tear_x(d, h, p) {   // rotate([0,90,0]): 2D +x -> case -z, 2D +y -> case +y
    v = p == "+z" ? [-1,0] : p == "-z" ? [1,0] : p == "+y" ? [0,1] : [0,-1];
    rotate([0,90,0]) linear_extrude(h) tear2d(d, v);
}
module tear_y(d, h, p) {   // rotate([-90,0,0]): 2D +x -> case +x, 2D +y -> case -z
    v = p == "+x" ? [1,0] : p == "-x" ? [-1,0] : p == "+z" ? [0,-1] : [0,1];
    rotate([-90,0,0]) linear_extrude(h) tear2d(d, v);
}
module tear_z(d, h, p) {
    v = p == "+x" ? [1,0] : p == "-x" ? [-1,0] : p == "+y" ? [0,1] : [0,-1];
    linear_extrude(h) tear2d(d, v);
}

module vent_slot(x0, len, z0, hs, right=false) {
    yo = right ? OW + 0.1 : -0.1;
    yi = right ? OW - wall - 0.1 : wall + 0.1;
    hull() {
        translate([x0, yo, z0]) cube([len, 0.01, hs]);
        translate([x0, yi, z0 + wall + 0.2]) cube([len, 0.01, hs]);
    }
}

module prongs(n) {
    tot = n*prong_t + (n-1)*prong_gap;
    for (i = [0:n-1])
        translate([0, -tot/2 + i*(prong_t + prong_gap) + prong_t, 0])
            rotate([90,0,0]) linear_extrude(prong_t) children();
}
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
module back_finger_2d() {
    difference() {
        union() {
            hull() {
                translate([-0.6, -prong_r]) square([0.6, prong_r + mount_hole_h + sqrt(2)*prong_r]);
                translate([mount_hole_h, 0]) circle(r=prong_r);
            }
            // concave fillet in the lower root corner (the finger's straight lower edge meets the pad);
            // without it this sharp corner is the hot spot for twist, side knock and clamp (FEA)
            if (prong_end_fillet > 0) translate([0, -prong_r]) difference() {
                translate([-0.6, -prong_end_fillet]) square([prong_end_fillet + 0.6, prong_end_fillet + eps]);
                translate([prong_end_fillet, -prong_end_fillet]) circle(r=prong_end_fillet);
            }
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

// HQ mount tab outlines in (dy, r): r = distance from the lens axis along the tab direction
tripod_2d = [[-10, 13.5], [10, 13.5], [12, 19], [hq_tripod_end/2, 23], [hq_tripod_end/2, hq_w/2 + hq_tripod_len],
             [-hq_tripod_end/2, hq_w/2 + hq_tripod_len], [-hq_tripod_end/2, 23], [-12, 19]];
lock_2d = [[-hq_lock_w/2, 15], [hq_lock_w/2, 15], [hq_lock_w/2, hq_w/2 + hq_lock_len], [-hq_lock_w/2, hq_w/2 + hq_lock_len]];
// extrude a tab outline along X between u0..u1; up = tripod (+Z) or lock (-Z)
module hq_tab(pts, u0, u1, up=true, off=0) {
    translate([cam_xf + u0, cam_yc, lens_z]) rotate([90,0,90]) linear_extrude(u1 - u0)
        mirror([0, up ? 0 : 1]) offset(delta=off) polygon(pts);
}

// =====================================================================
//  FLOOR VENT LAYOUT
// =====================================================================
floor_ko = concat(
    [for (s = lid_screws) [s[0]-5.5, s[1]-5.5, s[0]+5.5, s[1]+5.5]],
    [[sd_xy[0]-6, sd_xy[1]-8, sd_xy[0]+6, sd_xy[1]+8]],
    [[btn_xy[0]-4, btn_xy[1]-5.5, btn_xy[0]+8, btn_xy[1]+5.5]],
    [[led_xy[0]-3, led_xy[1]-3, led_xy[0]+3, led_xy[1]+3]],
    mount_pos == "bottom" ? [[front_out - bpad_l - mount_pad - 2, mnt_y - pad_w/2 - mount_pad - 2, OL + 1, mnt_y + pad_w/2 + mount_pad + 2]] : [],
    [[cam_xb - 1, cam_yc - hq_w/2 - fence_gap - fence_t - 1.5, OL + 1, OW + 1]],      // camera supports + side-screw boss
    [[front_in - 1.5, -1, OL + 1, OW + 1]]);
function hits(r, k) = r[0] < k[2] && r[2] > k[0] && r[1] < k[3] && r[3] > k[1];
function free(r) = len([for (k = floor_ko) if (hits(r, k)) 1]) == 0;
vent_l = 6;  vent_w = 2;
floor_vents = [for (vx = [wall + 1.5 : vent_l + 2.5 : front_in - 2 - vent_l],
                    vy = [wall + 4 : vent_w + 3 : OW - wall - 4 - vent_w])
                   let(r = [vx, vy, vx + vent_l, vy + vent_w]) if (free(r)) r];

// =====================================================================
//  BODY  (floor + front wall + HQ camera supports + bottom mount)
// =====================================================================
module cam_supports() {
    // D-cut bosses (the D-cut comes from cam_clear()) with a flared foot
    for (c = cam_holes) translate([cam_xf, c[0], c[1]]) rotate([0,90,0]) {
        cylinder(d=boss_d, h=boss_len + eps);
        translate([0, 0, boss_len - 3]) cylinder(d1=boss_d, d2=boss_d + 5, h=3 + eps);
    }
    // side fences: floor -> top edge of the PCB, wall -> just behind the PCB (lateral locators)
    for (s = [-1, 1]) {
        y_in = cam_yc + s*(hq_w/2 + fence_gap);
        y_out = y_in + s*fence_t;
        translate([cam_xb + 0.4, min(y_in, y_out), floor_t - eps])
            cube([front_in - cam_xb - 0.4 + eps, fence_t, cam_zt - floor_t + eps]);
        // web under the PCB edge, joining the fence to the bosses (stops 0.3 short of the PCB)
        translate([cam_xf + 0.3, min(cam_yc + s*(hq_hole + boss_d/2 - 1), y_in), cam_zb])
            cube([front_in - cam_xf - 0.3 + eps, abs(y_in - (cam_yc + s*(hq_hole + boss_d/2 - 1))) + eps, hq_w]);
    }
    // gussets: lower bosses -> floor
    for (dy = [-hq_hole, hq_hole])
        translate([cam_xf + 0.3, cam_yc + dy - 1.25, floor_t - eps])
            cube([front_in - cam_xf - 0.3 + eps, 2.5, lens_z - hq_hole - floor_t + eps]);
    // tripod anchor bracket (optional)
    if (tripod_anchor)
        hull() {
            translate([cam_xf + hq_tripod_u[0], cam_yc - 10, anc_z0]) cube([front_in - cam_xf - hq_tripod_u[0] + eps, 20, anc_t]);
            translate([front_in - eps, cam_yc - 10, anc_z0]) cube([eps, 20, anc_t + 8]);
        }
}

// everything the HQ camera occupies (+ clearance), subtracted from the body
module cam_clear() {
    // mount body + back-focus ring, through the front wall; 1 mm chamfer outside
    translate([cam_xf - eps, cam_yc, lens_z]) rotate([0,90,0])
        cylinder(d=hq_ring_d + 2*ring_clear, h=front_out - cam_xf + 1);
    translate([front_out - 1, cam_yc, lens_z]) rotate([0,90,0])
        cylinder(d1=hq_ring_d + 2*ring_clear, d2=hq_ring_d + 2*ring_clear + 2 + 2*eps, h=1 + eps);
    // tabs
    hq_tab(tripod_2d, hq_tripod_u[0] - tab_clear, hq_tripod_u[1] + tab_clear - 0.05, true, tab_clear);
    hq_tab(lock_2d, hq_lock_u[0] - tab_clear, hq_lock_u[1] + tab_clear - 0.05, false, tab_clear);
    // back-focus lock screw head + hex key path (sideways, assumed on the +Y side of the clamp)
    translate([cam_xf + (hq_lock_u[0] + hq_lock_u[1])/2, cam_yc, cam_zb - hq_lock_len/2]) rotate([-90,0,0]) cylinder(d=4.5, h=hq_w/2);
    // PCB (+0.3) so the fences never touch it
    translate([cam_xb - 0.3, cam_yc - hq_w/2 - 0.3, cam_zb - 0.3]) cube([hq_t + 0.6, hq_w + 0.6, hq_w + 0.6]);
}

module body() {
    fy0 = wall + tol;  fy1 = OW - wall - tol;
    cam_hd = cam_fix == "insert" ? m25_insert_d : m25_clear_d;
    tongue = [8, 6];
    intersection() {
        translate([-1, -50, -50]) cube([front_out + 1, OW + 100, H + 100]);
        difference() {
            union() {
                translate([wall + tol, fy0, 0]) cube([front_out - wall - tol, fy1 - fy0, floor_t]);
                translate([front_in, fy0, 0]) cube([front_t, fy1 - fy0, H - top_t - tol]);
                cam_supports();
                // side-screw boss on the USB-side fence foot (axis along Y; solid -> point to the bed = +X)
                hull() {
                    translate([ss_x, fy1 - ss_boss_l, ss_z]) tear_y(ss_boss_d, ss_boss_l, "+x");
                    // solid to the floor and the front wall (no trapped voids next to the gusset)
                    translate([ss_x - ss_boss_d/2, fy1 - ss_boss_l, floor_t - eps])
                        cube([front_in - ss_x + ss_boss_d/2 + eps, ss_boss_l, ss_z - floor_t]);
                }
                if (pwr_button == "flex")
                    translate([btn_xy[0], btn_xy[1], floor_t - eps])
                        cylinder(d=3, h=max(0.1, pi_z0 - btn_protrude - floor_t - 0.3) + eps);
                if (mount_pos == "bottom") bottom_mount();   // pad + root fillets + elephant-foot chamfer
            }
            cam_clear();
            // camera screws
            for (c = cam_holes) translate([cam_xf - eps, c[0], c[1]]) rotate([0,90,0]) {
                if (cam_fix == "insert") cylinder(d=cam_hd, h=m25_insert_depth);
                else {
                    cylinder(d=cam_hd, h=front_out - cam_xf + 1);
                    translate([0, 0, cam_seat_x - cam_xf]) cylinder(d=m25_head_d, h=cam_cb + 1);
                }
            }
            // side screw insert (hole -> point to print-up = -X)
            translate([ss_x, fy1 + eps, ss_z]) rotate([0,0,180])
                tear_y(lid_fix == "insert" ? m3_insert_d : m3_selftap_d, lid_fix == "insert" ? m3_insert_depth : 7, "+x");
            // tripod anchor clearance hole (axis Z, horizontal in print -> point to -X)
            if (tripod_anchor) translate([anc_x, cam_yc, anc_z0 - 1]) tear_z(q20_clear_d, anc_t + 10, "-x");
            for (s = lid_screws) translate([s[0], s[1], -1]) cylinder(d=m3_clear_d, h=floor_t + 2);
            translate([sd_xy[0] - 1.5, sd_xy[1] - 6.5, -1]) cube([3.0, 13, floor_t + 2]);
            hull() for (dx = [-2.5, 2.5], dy = [-4.5, 4.5])
                translate([sd_xy[0] + dx, sd_xy[1] + dy, -eps]) cylinder(r=2, h=1.2);
            if (pwr_button == "pin") {
                translate([btn_xy[0], btn_xy[1], -1]) cylinder(d=2.2, h=floor_t + 2);
                translate([btn_xy[0], btn_xy[1], -eps]) cylinder(d1=4.5, d2=2.2, h=1.1);
            }
            if (pwr_button == "flex") {
                tx0 = btn_xy[0] - 2;  ty0 = btn_xy[1] - tongue[1]/2;
                difference() {
                    translate([tx0 - 0.8, ty0 - 0.8, -1]) cube([tongue[0] + 0.8, tongue[1] + 1.6, floor_t + 2]);
                    translate([tx0, ty0, -2]) cube([tongue[0] + 1, tongue[1], floor_t + 4]);
                }
                translate([tx0, ty0, -1]) cube([tongue[0] - 2, tongue[1], 1 + floor_t - 1.2]);
            }
            if (led_window) translate([led_xy[0], led_xy[1], -1]) cylinder(d=2.5, h=floor_t + 2);
            if (vents)
                for (r = floor_vents) translate([r[0], r[1], -1]) cube([r[2] - r[0], r[3] - r[1], floor_t + 2]);
        }
    }
}

// =====================================================================
//  LID
// =====================================================================
// side-vent keep-outs [x0, x1, z0, z1] per side
vko_left  = [[fblk_x, fblk_x + blk_l, 0, floor_t + blk_h + blk_w]];
vko_right = concat(
    [[wall, wall + bblk_l, 0, floor_t + blk_h + bblk_l]],
    [[usbc_c[0] - usbc_cut[0]/2, usbc_c[0] + usbc_cut[0]/2, usbc_c[1] - usbc_cut[1]/2, usbc_c[1] + usbc_cut[1]/2]],
    rtc_battery ? [[0, bat_c[0] + bat_d/2, bat_c[1] - bat_d/2, bat_c[1] + bat_d/2]] : [],
    [[ss_x - 5, ss_x + 5, 0, ss_z + 5]],
    [[cam_xb, front_in, 0, cam_zt]]);                  // fence covers the wall here
function vblocked(xr, zr, ko) = len([for (b = ko) if (xr[0] < b[1] + 2 && xr[1] > b[0] - 2 && zr[0] < b[3] + 2 && zr[1] > b[2] - 2) 1]) > 0;

module lid() {
    pi_hd = pi_fix == "insert" ? m25_insert_d : m25_selftap_d;
    pi_hdep = pi_fix == "insert" ? m25_insert_depth : 5.5;
    l_hd = lid_fix == "insert" ? m3_insert_d : m3_selftap_d;
    l_hdep = min(lid_fix == "insert" ? m3_insert_depth : 7, blk_h - 0.8);
    so_d = pi_fix == "insert" ? 7 : 6;
    difference() {
        union() {
            difference() {
                rounded_box([OL, OW, H], corner_r);
                translate([wall, wall, -1]) cube([OL, OW - 2*wall, ceil_z + 1]);
            }
            // front lip frame (sides + top) in front of the body's front wall
            if (lip_t > 0) {
                x0 = front_out + tol;
                for (y0 = [wall - eps, OW - wall - lip_w]) translate([x0, y0, 0]) cube([OL - x0, lip_w + eps, ceil_z + eps]);
                translate([x0, wall - eps, ceil_z - lip_w]) cube([OL - x0, OW - 2*wall + 2*eps, lip_w + eps]);
            }
            for (p = pi_holes)
                translate([wall - eps, p[0], p[1]]) tear_x(so_d, pi_standoff_h + eps, "+z");
            // front GPIO-side screw block (45 deg top toward the side wall)
            hull() {
                translate([fblk_x, wall, floor_t]) cube([blk_l, blk_w, blk_h]);
                translate([fblk_x, wall - eps, floor_t]) cube([blk_l, eps, blk_h + blk_w]);
            }
            // back USB-side screw block
            hull() {
                translate([wall - eps, OW - wall - blk_w, floor_t]) cube([bblk_l, blk_w + eps, blk_h]);
                translate([wall - eps, OW - wall - blk_w, floor_t]) cube([eps, blk_w + eps, blk_h + bblk_l]);
            }
            translate([front_in - tol - 2, wall - eps, ceil_z - 5]) cube([2, OW - 2*wall + 2*eps, 5 + eps]);
            if (rtc_battery)
                translate([bat_c[0], OW - wall + eps, bat_c[1]]) rotate([90,0,0])
                    difference() {
                        cylinder(d=bat_d + 2.6, h=0.9);
                        translate([0,0,-1]) cylinder(d=bat_d + 0.8, h=3);
                        translate([-3, -bat_d, -1]) cube([6, bat_d/2, 3]);
                    }
            // back mount: doubler pad (all edges 45 deg) + fingers with root fillets
            if (back_pad > 0) back_mount();
            if (mount_pos == "quarter20")
                translate([-back_pad - q20_boss_l, mnt_y, bmz]) tear_x(q20_boss_d, q20_boss_l + eps, "+z");
        }
        for (p = pi_holes)
            translate([pcb_back - pi_hdep, p[0], p[1]]) rotate([0,90,0]) cylinder(d=pi_hd, h=pi_hdep + 1);
        for (s = lid_screws) translate([s[0], s[1], floor_t - eps]) cylinder(d=l_hd, h=l_hdep);
        // Trellis Cam badge (deboss)
        brand_cut();
        // horizontal side screw through the USB-side wall (hole -> point to print-up = -Z)
        translate([ss_x, OW - wall - 1, ss_z]) tear_y(m3_clear_d, wall + 2, "-z");
        y_cut(usbc_c[0], usbc_c[1], usbc_cut[0], usbc_cut[1], OW - wall - 1, wall + 2);
        if (usb_a_cutout) {
            u = pmap(stack_bx[1], usb3_by);
            translate([pcb_front + usb_up_cz - 4.25, u[0] - 7.5, ceil_z - 1]) cube([8.5, 15, top_t + 2]);
        }
        // 1/4"-20 nut pocket, inserted from inside (vertex toward print-up = -Z) + bolt hole
        if (mount_pos == "quarter20") {
            translate([-back_pad - q20_boss_l + 2, mnt_y, bmz]) rotate([0,90,0]) linear_extrude(q20_boss_l + back_pad + wall)
                hull() {   // 45 deg roof over the hex (point -> -Z = print-up)
                    circle(d=(q20_nut_af + 0.3)/cos(30), $fn=6);
                    translate([(q20_nut_af + 0.3)/2*sqrt(2), 0]) square(eps, center=true);
                }
            translate([-back_pad - q20_boss_l - 1, mnt_y, bmz]) tear_x(q20_clear_d, q20_boss_l + 2, "-z");
        }
        if (vents) {
            lows  = [4.5, 10.5];
            mids  = cooling == "active" ? [32, 38, 44, 50, 56] : [];
            highs = [for (i = [0:4]) ceil_z - 34 + 6*i];
            for (right = [false, true], z0 = concat(lows, mids, highs),
                 vx = [wall + 1.5 : 7.5 : front_in - tol - 7]) {
                xr = [vx, vx + 6];  zr = [z0, z0 + 1.8 + wall + 0.2];
                if (!vblocked(xr, zr, right ? vko_right : vko_left)) vent_slot(vx, 6, z0, 1.8, right);
            }
        }
    }
}

// =====================================================================
//  HOOD  (push-on, flared at the field angle of hood_f; print wide end down)
// =====================================================================
hood_ang = atan(sensor_half_diag / hood_f) + 5;
module hood() {
    r_grip = lens_d/2 + 0.2;                 // sleeve ID radius
    r0 = lens_d/2 - 0.8;                     // stop lip: rests on the lens front rim
    r1 = r0 + hood_len*tan(hood_ang);
    // z = 0 at the scene (wide) end
    difference() {
        union() {
            cylinder(r1=r1 + hood_t, r2=r_grip + hood_t, h=hood_len, $fn=96);
            translate([0, 0, hood_len - eps]) cylinder(r=r_grip + hood_t, h=hood_grip, $fn=96);
        }
        translate([0, 0, -eps]) cylinder(r1=r1, r2=r0, h=hood_len + 2*eps, $fn=96);
        translate([0, 0, hood_len]) cylinder(r=r_grip, h=hood_grip + 1, $fn=96);
        // 4 slits so the sleeve grips
        for (a = [0:90:270]) rotate(a) translate([0, -0.6, hood_len + 2]) cube([r_grip + hood_t + 1, 1.2, hood_grip]);
    }
}

// =====================================================================
//  COLLAR  (split clamp ring, M3 pinch screw + nut; print flat)
// =====================================================================
module collar() {
    ri = lens_d/2 + collar_clear;  ro = ri + 3;
    difference() {
        union() {
            cylinder(r=ro, h=collar_w, $fn=96);
            translate([ro - 2, -6, 0]) cube([9, 12, collar_w]);      // ears
        }
        translate([0, 0, -1]) cylinder(r=ri, h=collar_w + 2, $fn=96);
        translate([0, -1, -1]) cube([ro + 10, 2, collar_w + 2]);       // split
        translate([ro + 3, 7, collar_w/2]) rotate([90,0,0]) cylinder(d=m3_clear_d, h=14);
        translate([ro + 3, -4.5, collar_w/2]) rotate([90,0,0]) rotate(30) cylinder(d=6.4/cos(30), h=3, $fn=6);  // M3 nut
    }
}

// =====================================================================
//  PLACEHOLDERS (assembly view only)
// =====================================================================
module pbox(r, h, col="Silver", x0 = pcb_front) {
    a = pmap(r[0], r[3]);  b = pmap(r[2], r[1]);
    color(col) translate([x0, a[0], a[1]]) cube([h, b[0] - a[0], b[1] - a[1]]);
}
module pi_placeholder() {
    pbox([0, 0, pi_l, pi_w], pi_t, "ForestGreen", pcb_back);
    pbox([usbc_x - 4.5, -usbc_over, usbc_x + 4.5, 7.4], usbc_h);
    for (hx = hdmi_x) pbox([hx - 3.6, -hdmi_over, hx + 3.6, 6.0], hdmi_h);
    for (mx = mipi_bx) pbox([mx - 1.5, mipi_by[0], mx + 1.5, mipi_by[1]], mipi_h, "Tan");
    pbox([bat_b[0] - 2.2, bat_b[1] - 1.5, bat_b[0] + 2.2, bat_b[1] + 1.5], 4.3, "Ivory");
    pbox([uart_b[0] - 2.7, uart_b[1] - 1.5, uart_b[0] + 2.7, uart_b[1] + 1.5], 4.4, "Ivory");
    pbox([stack_bx[0], 1.2, stack_bx[1], 18.2], 13.5);
    pbox([stack_bx[0], 20.5, stack_bx[1], 37.7], eth_h, "RoyalBlue");
    pbox([stack_bx[0], 38.5, stack_bx[1], 55.5], eth_h);
    pbox(gpio_b, 8.5, "Black");
    pbox(poe_b, 8.5, "Black");
    pbox(fan_b, 4.3, "Ivory");
    pbox(pcie_b, 2.5, "Tan");
    pbox([-btn_protrude, btn_by - 1.5, 3.5, btn_by + 1.5], 3.5, "White");
    pbox([-0.3, led_by - 0.8, 1.5, led_by + 0.8], 1.2, "Lime");
    c = pmap(-sd_protrude, sd_by + 5.5);
    color("Black") translate([pcb_back - sd_cx - 0.4, c[0], c[1]]) cube([0.8, 11, 15]);
    if (cooling == "active") {
        pbox(ac_b, ac_h - 1, "LightSteelBlue");
        pbox(ac_fan_b, 0.6, "DimGray", pcb_front + ac_h - 1);
    } else pbox(hs_b, hs_h, "LightSteelBlue");
    if (rtc_battery)
        color("Silver") translate([bat_c[0], OW - wall - 1, bat_c[1]]) rotate([90,0,0]) cylinder(d=bat_d, h=bat_t - 0.5);
}

module cam_placeholder() {
    color("SeaGreen") translate([cam_xb, cam_yc - hq_w/2, cam_zb]) difference() {
        cube([hq_t, hq_w, hq_w]);
        for (dy = [-hq_hole, hq_hole], dz = [-hq_hole, hq_hole])
            translate([-1, hq_w/2 + dy, hq_w/2 + dz]) rotate([0,90,0]) cylinder(d=hq_hole_d, h=4);
    }
    color("Beige") translate([cam_xb - hq_conn_t, cam_yc - hq_conn_w/2, cam_zt - hq_conn_h]) cube([hq_conn_t, hq_conn_w, hq_conn_h]);
    color([0.2, 0.2, 0.22]) {
        translate([cam_xf, cam_yc, lens_z]) rotate([0,90,0]) cylinder(d=hq_body_d - 3, h=hq_ring_u[0] + eps);
        translate([cam_xf + hq_ring_u[0], cam_yc, lens_z]) rotate([0,90,0]) cylinder(d=hq_ring_d, h=hq_ring_u[1] - hq_ring_u[0], $fn=40);
        hq_tab(tripod_2d, hq_tripod_u[0], hq_tripod_u[1], true);
        hq_tab(lock_2d, hq_lock_u[0], hq_lock_u[1], false);
    }
}

module lens_placeholder() {
    x0 = cam_xf + hq_ring_u[1];
    x1 = x0 + lens_adapter;
    if (lens_adapter > 0)
        color("Silver") translate([x0, cam_yc, lens_z]) rotate([0,90,0]) cylinder(d=31, h=lens_adapter);
    color([0.12, 0.12, 0.12]) translate([x1, cam_yc, lens_z]) rotate([0,90,0]) {
        cylinder(d=min(lens_d, 30), h=lens_len*0.15);
        translate([0, 0, lens_len*0.15]) cylinder(d=lens_d, h=lens_len*0.85);
    }
    // zoom + focus thumbscrews (positions/angles are just an example)
    for (t = [[0.35, -60], [0.7, 30]])
        color("Silver") translate([x1 + lens_len*t[0], cam_yc, lens_z]) rotate([t[1], 0, 0])
            translate([0, 0, lens_d/2 - 1]) { cylinder(d=3, h=ts_len - 2); translate([0,0,ts_len-3]) cylinder(d=7, h=4); }
    if (show_hood)
        color("DarkSlateGray") translate([x1 + lens_len + hood_len, cam_yc, lens_z]) rotate([0,-90,0]) hood();
}

module ribbon(w=16, t=0.3) {
    x0 = mipi_top - 3;  x1 = x0 + 3 + cable_straight_pi;
    color("Orange") {
        translate([x0, cam_yc - w/2, z_conn - t/2]) cube([x1 - x0, w, t]);
        translate([x1, cam_yc, z_conn - cable_r]) rotate([90,0,0])
            rotate_extrude(angle=90) translate([cable_r - t/2, -w/2]) square([t, w]);
        translate([x_v - t/2, cam_yc - w/2, cam_zt - 3]) cube([t, w, z_conn - cable_r - cam_zt + 3]);
    }
}

module cut(col="DimGray") {
    if (cutaway) intersection() { children(); color(col) translate([-80, -50, -80]) cube([400, cam_yc + 50, 400]); }
    else children();
}
module sl(c, dz=0) color(c) translate([0, 0, dz]) linear_extrude(0.1)
    projection(cut=true) rotate([-90, 0, 0]) translate([0, -cam_yc, 0]) children();

// =====================================================================
//  OUTPUT
// =====================================================================
if (part == "body") {
    if (print_orient) translate([0, 0, front_out]) rotate([0, 90, 0]) body();   // front face on the bed
    else body();
} else if (part == "lid") {
    if (print_orient) translate([0, OW, H]) rotate([180, 0, 0]) lid();      // top on the bed
    else lid();
} else if (part == "inlay") {
    if (print_orient) translate([0, OW, H]) rotate([180, 0, 0]) brand_inlay();   // same placement as the lid
    else brand_inlay();
} else if (part == "hood") {
    hood();                                                                  // wide end on the bed
} else if (part == "collar") {
    collar();
} else if (part == "section") {
    sl("Gainsboro") body();
    sl("SteelBlue") lid();
    sl("ForestGreen", 0.2) pi_placeholder();
    sl("SeaGreen", 0.3) cam_placeholder();
    sl("DimGray", 0.3) lens_placeholder();
    sl("Orange", 0.4) ribbon(t=0.6);
    color("Black") translate([0, 0, 1]) {
        translate([OL + lens_len + 12, lens_z - 1.5]) text("lens (points DOWN in use)", size=2.6);
        translate([OL + lens_len + 12, cam_zt - 2]) text("HQ: connector + tripod tab UP (rotate 180)", size=2.4);
        translate([OL + lens_len + 12, z_conn + 4]) text("Pi 5 MIPI (top-entry)", size=2.4);
        translate([-30, pi_z0 + 45]) text("Pi 5", size=4);
        translate([-30, bmz]) text("mount (UP)", size=2.4);
    }
} else rotate(in_use_view ? [0, 90, 0] : [0, 0, 0]) {
    cut("Gray") color("LightGray", xray ? 0.3 : 1) body();
    translate([0, 0, explode]) {
        cut("SteelBlue") color("SteelBlue", xray ? 0.22 : explode > 0 || cutaway ? 1 : 0.35) lid();
        cut() pi_placeholder();
        if (show_keepout)
            color("Red", 0.3) translate([pcb_back - 2, ko_y[0], ko_z[0]])
                cube([8, ko_y[1] - ko_y[0], ko_z[1] - ko_z[0]]);
    }
    cut("SeaGreen") cam_placeholder();
    if (show_lens) cut() lens_placeholder();
    if (explode == 0) cut("Orange") ribbon();
}
