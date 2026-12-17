// =====================================================================
//  Trellis Cam -- parametric 3D-printable case
//  Raspberry Pi 5  +  Raspberry Pi Camera Module 3 (standard/wide)
//  GoPro-style 2/3-prong mount.  OpenSCAD 2021.01+.  Units: mm.
//  (The older Pi Zero 2 W design lives in ./zero2w/.)
// ---------------------------------------------------------------------
//  ARCHITECTURE (why it looks like this)
//   * The Pi 5 stands UPRIGHT behind the camera: board vertical, microSD
//     end DOWN, component side facing the camera (front).  Raspberry Pi
//     recommends vertical mounting for airflow; it also puts the microSD
//     slot, power button and status LED in the floor (pointing down, away
//     from drips) and the USB-C socket low on a side wall.
//   * The Pi 5 MIPI (CAM/DISP) connectors are top-entry: the ribbon leaves
//     the board at 90 deg, straight toward the camera.  The camera is
//     mounted CONNECTOR EDGE DOWN (its natural, upright orientation: no
//     software flip) high on the front wall, in front of the USB/Ethernet
//     stack, and the ribbon ENTERS ITS CONNECTOR FROM BELOW.
//     Why: every bend in this case lies in one plane, and in-plane bends
//     cannot change which way the camera ends up facing.  The prototype
//     build (official Standard-Mini 200 mm cable, same-side contacts, both
//     ends seated per Raspberry Pi) showed that this cable delivers the
//     camera connector edge DOWN.  The first design (connector UP, cable
//     coming down into it) could only be met with a half twist.
//   * cable = "stub" (38 mm Zero stub): one 90 deg bend UP out of the Pi
//     connector, straight up into the camera.
//   * cable = "fold" (official 150/200 mm Standard-Mini cable): Z-fold of
//     three vertical runs (UP in front of the Ethernet jack / DOWN / UP into
//     the camera) with two 180 deg folds of r = fold_r.  The bottom fold
//     rolls with the cable length.  A lower cage of side fences and wedge
//     lips on the body keeps the pack in its band below the camera.
//   * "body" = chassis: floor plate + front wall.  Carries the camera
//     (M2 bosses), lens aperture / window pocket, floor vents, microSD
//     slot + finger scoop, power-button access, LED window and the bottom
//     GoPro fingers.  Printed FRONT FACE DOWN -> no supports.
//   * "lid"  = cover: top + back + two sides (open bottom & front).
//     Carries the Pi on 4 teardrop standoffs on the back wall, the USB-C
//     cutout, angled side vents, the RTC-battery pad and (optionally) the
//     back GoPro fingers.  Printed TOP DOWN -> no supports.
//   * The lid drops over the body and is held by 3x M3 screws driven from
//     underneath the floor (2 front blocks, 1 back block).  There is no
//     4th screw: the 4th corner is next to the Wi-Fi antenna.  A rib under
//     the lid top captures the top edge of the front wall.
//
//  Coordinates (assembled, in use): X = toward the lens (front),
//  Y = across, Z = up.  Origin = back-left-bottom outer corner.
//  Pi coords: bx from the microSD edge (0..85), by from the USB-C edge
//  (0..56), component side = +X.  pmap(bx,by) -> case [y, z].
// =====================================================================

/* [Output] */
part = "assembly";          // [body, lid, assembly, section, inlay]  inlay = two-colour branding insert (print with the lid)
print_orient = true;        // body/lid: rotate into print orientation for STL export
show_keepout = true;        // assembly: show assumed Wi-Fi antenna keep-out zone
explode = 0;                // assembly: lift the lid by this many mm
cutaway = false;            // assembly: cut the shells at the lens axis to see inside
xray = false;               // assembly: draw both shells translucent (used for preview.png)

/* [Camera] */
cam_variant = "standard";   // [standard, wide]  (PCB/holes identical, lens stack differs)
cam_fix = "insert";         // [selftap, insert]  M2 camera screws
window = true;              // recess for a thin protective window on the front face
window_d = 15;              // window disc diameter (e.g. 15 mm x 1 mm acrylic / cover glass)
window_t = 1.0;             // window thickness
mipi_port = "eth";          // [eth, hdmi]  which CAM/DISP connector: nearer the Ethernet jack or the micro-HDMI ports
cable = "stub";             // [stub, fold]  stub = short ribbon, one bend (38 mm Zero stub)
                            //   fold = official Standard-Mini 150/200 mm cable stored as a Z-fold in a cage (case ~12 mm deeper)
cable_len = 38;             // ribbon length (22-pin -> 15-pin, same-side contacts).  stub: 25..60, only checked.
                            //   fold: 150 or 200 (anything ~100..205); sets where the bottom fold sits
fold_r = 3.0;               // fold: inner radius of the two 180 deg folds (= 10x a 0.3 mm ribbon; don't go below 2)

/* [Pi] */
pi_fix = "insert";          // [selftap, insert]  M2.5 Pi screws
pi_standoff_h = 8;          // back wall -> back face of the Pi PCB (back-side parts, M3 block, chimney airflow)

/* [Cooling] */
cooling = "passive";        // [passive, active]  passive = stick-on/clip-on heatsink, active = official Active Cooler
hs_h = 10;                  // passive: max heatsink height above the PCB top face (envelope)
ac_h = 11;                  // active: official Active Cooler height above the PCB (drawing: ~10.5) + margin
cool_clear = 1.0;           // heatsink/cooler top -> camera connector

/* [Access] */
pwr_button = "pin";         // [pin, flex, none]  pin = paper-clip hole, flex = printed flexure button
led_window = true;          // hole under the STAT/PWR LEDs
usb_a_cutout = false;       // opening in the TOP over the outer USB 3 port (sheltered sites only!)
rtc_battery = true;         // locating ring for the official RTC battery (ML-2020) on the inside of the USB-C side wall

/* [Lid screws] */
lid_fix = "insert";         // [selftap, insert]  M3 lid screws

/* [Mount] */
mount_pos = "back";         // [back, bottom, quarter20, none]  back = lid back wall at the centre of mass:
                            //   with the lens DOWN the case hangs plumb under the bolt (default, strongest)
mount_prongs = 2;           // [2, 3]  2 = camera-side standard (fits normal 3-prong GoPro mounts)
prong_t = 3.0;              // finger thickness          (community std ~3.0)
prong_gap = 3.2;            // gap between fingers        (community std 3.1-3.3)
prong_r = 7.5;              // finger end radius          (15 mm wide fingers)
mount_hole_d = 5.2;         // M5 thumb screw clearance
mount_hole_h = 13;          // bolt axis distance from the pad surface (>= prong_r for rotation)
back_mount_z = -1;          // back mount: bolt height above case bottom (-1 = half the case height ~ centre of mass)
mount_pad = 2.5;            // doubler pad between the wall and the fingers/nut boss (spreads the load; 0 = off)
prong_end_fillet = 2;       // lower root-corner fillet of the back fingers (FEA: needed for twist/side knock)
prong_fillet = 1.2;         // concave root fillet on both faces of every finger (<= mount_hole_h - prong_r - 0.3:
                            //   the mating fingers' round ends must still clear it)
prong_gusset = 3;           // bottom mount: in-plane gusset behind the fingers' back edge
ef_chamfer = 0.4;           // bottom mount: 45 deg chamfer on the bed-side edges of fingers + pad (elephant foot)

/* [Branding] */
branding = "logo+text";     // [logo+text, logo, none]  Trellis Cam badge (see branding/branding.scad)
branding_face = "top";      // [top, side]  top = lid top (logo + "Trellis"/"Cam"); side = GPIO-side wall (logo only)
branding_depth = 0.4;       // deboss depth: 2 layers; keeps top_t/wall - depth >= 1.6 mm (the USB stack is 0.7 mm under the top)
branding_logo_h = 28;       // logo height (mm); >= 28 keeps every line >= 0.8 mm and gap >= 0.6 mm
branding_cap = 6;           // wordmark cap height (mm)

/* [Style] */
style = "classic";          // [classic, bio]  bio = organic "seed pod" shell, leaf vents, vein texture, root ribs (bio/bio.scad)
vent_pattern = "auto";      // [auto, slots, leaf, voronoi]  auto = slots for classic, leaf for bio
texture = "auto";           // [auto, none, veins]  auto = none for classic, veins for bio (side walls)
bio_grow = 1.0;             // bio: lid side/back walls grow outward by this much (<= 3; 1 keeps the print time within +25 %)

/* [Shell & fit] */
tol = 0.25;                 // clearance between body and lid (per side)
wall = 2.0;                 // side / back walls of the lid
top_t = 2.0;                // lid top
floor_t = 2.0;              // body floor
front_t = 3.0;              // body front wall (camera bulkhead)
corner_r = 2.0;             // outer vertical edge radius
vents = true;

/* [Hidden] */
use <branding/branding.scad>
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
q20_nut_af = 11.11;  q20_nut_t = 5.56;  q20_clear_d = 6.6;    // 1/4"-20 hex nut (7/16" AF, 7/32"), as hq/

// ---------------------------------------------------------------------
//  Raspberry Pi 5  (Pi coords: bx from the microSD edge, by from the
//  USB-C edge).  Source: official mechanical drawing RP-008347-DS-1 /
//  product brief RP-008348-DS-10.  "scaled" = measured off that 1:1 drawing.
// ---------------------------------------------------------------------
pi_l = 85;  pi_w = 56;                // VERIFIED
pi_holes_b = [[3.5, 3.5], [61.5, 3.5], [3.5, 52.5], [61.5, 52.5]];  // VERIFIED 58 x 49, 3.5 from edges
pi_hole_d = 2.7;                      // VERIFIED
pi_t = 1.6;                           // ASSUMED PCB thickness
pi_back_h = 3.0;                      // ASSUMED tallest back-side part / pin tail
usbc_x = 11.2;                        // VERIFIED USB-C centre from microSD edge
hdmi_x = [25.8, 39.2];                // VERIFIED micro-HDMI centres
usbc_h = 3.2;  hdmi_h = 3.4;          // drawing side-view labels (read as heights: ASSUMED)
usbc_cz = 1.6;                        // ASSUMED USB-C centre height above the PCB
usbc_over = 1.4;  hdmi_over = 1.6;    // scaled: overhang past the USB-C edge
mipi_bx = [48.8, 55.0];               // scaled: CAM/DISP connector centres [hdmi-side, eth-side]
mipi_by = [0.6, 16.1];                // scaled: connector length along the board edge
mipi_cy = 8.35;                       // -> ribbon / camera centre line
mipi_h = 4.1;                         // drawing side-view label (ASSUMED height)
bat_b = [19.0, 4.8];                  // scaled: J5 "BAT" JST-SH, right of USB-C (docs)
uart_b = [32.4, 3.9];                 // scaled
btn_by = 18.4;                        // VERIFIED power button (PSW) from USB-C edge
led_by = 13.3;                        // VERIFIED STAT/PWR LED light pipe
btn_cz = 1.75;                        // ASSUMED plunger centre above PCB
btn_protrude = 0.6;                   // scaled: plunger past the microSD edge
sd_by = 29.2;                         // ASSUMED microSD centre (Raspberry Pi STEP model bbox)
sd_protrude = 2.5;                    // ASSUMED card tail past the PCB edge
sd_cx = 0.9;                          // ASSUMED card plane behind the PCB back face
eth_h = 16.0;                         // ASSUMED tallest stack (USB) above PCB (drawing side view ~15.5)
eth_jack_h = 13.5;                    // ASSUMED Ethernet jack height above PCB (it is the part in the ribbon band)
stack_bx = [66, 88];                  // scaled; 3 mm overhang VERIFIED
usb3_by = 29.1;  usb2_by = 47;  eth_by = 10.2;   // VERIFIED port centres
usb_up_cz = 11.9;                     // ASSUMED outer USB port centre above PCB
gpio_b = [7.0, 50.2, 57.8, 55.3];     // scaled header footprint [bx0, by0, bx1, by1], 8.5 tall
poe_b = [59.1, 6.9, 64.0, 11.9];      // scaled 2x2 PoE header
fan_b = [65.3, 40.3, 69.7, 47.8];     // scaled fan JST (docs: between GPIO and USB 2.0)
pcie_b = [1.0, 24.6, 4.4, 35.3];      // scaled PCIe FFC
// Active Cooler (RP-008187): 63.5 x 42.5 x ~10.5, fan 30 x 30.  Placement scaled.
ac_b = [0.5, 6.8, 64.0, 49.3];
ac_fan_b = [27.4, 18.2, 57.4, 48.2];
// Passive heatsink envelope over SoC/RAM/PMIC
hs_b = [6.0, 6.0, 46.0, 46.0];
// Wi-Fi antenna (ASSUMED from board photo: triangular copper-free area
// between the corner hole, the Wi-Fi can and the PCIe connector)
ant_b = [0.0, 34.0, 9.0, 50.0];

// ---------------------------------------------------------------------
//  Camera Module 3  (VERIFIED from official std + wide drawings unless noted)
//  "cam z" measured from the FPC-connector edge of the PCB.
// ---------------------------------------------------------------------
cam_w = 25;  cam_h = 23.862;  cam_t = 1.12;
cam_hole_dy = 10.5;                   // holes 2.0 from the sides -> 21 mm spacing
cam_hole_z = [2.0, 14.5];             // -> 12.5 mm spacing
cam_lens_z = 14.4;                    // lens axis from connector edge, centred across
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
cable_straight_pi = 1.5;              // min. straight run out of the Pi MIPI latch (+X)
cable_straight_cam = 2.0;             // min. straight run into the camera connector (+Z: from below)
fpc_in_pi = 3.5;  fpc_in_cam = 4.0;   // ASSUMED cable length hidden inside each connector
// "fold" cable: ribbon body and fold cage
is_fold = cable == "fold";
fpc_t = 0.3;                          // ASSUMED ribbon thickness incl. shield, away from the stiffeners
fpc_w = 16;                           // 15-pin end (15 x 1 mm pitch); the body is taken as this wide (22-pin end ~11.5)
lip_t = 1.2;  lip_d = 2.0;            // backstop lips: depth (x), reach (y)
fen_t = 1.6;  fen_clr = 0.5;          // cage side fences: thickness, gap to the ribbon edge

// =====================================================================
//  DERIVED LAYOUT (do not edit unless you know why)
// =====================================================================
sd_gap = 1.0;                                          // floor top -> microSD edge of the PCB (button tip clears by 0.4)
side_gap = 1.0;                                        // far (GPIO) edge -> side wall
cam_over = cam_w/2 - mipi_cy;                          // camera overhangs the USB-C edge
usb_gap = cam_over + 0.85;                             // USB-C edge -> side wall
y_usb = wall + side_gap + pi_w;                        // case y of the USB-C edge
OW = y_usb + usb_gap + wall;                           // outer width
pi_z0 = floor_t + sd_gap;                              // case z of the microSD edge
pcb_back = wall + pi_standoff_h;
pcb_front = pcb_back + pi_t;
function pmap(bx, by) = [y_usb - by, pi_z0 + bx];

cool_h = cooling == "active" ? ac_h : hs_h;
ceil_z = pi_z0 + stack_bx[1] + 0.7;                    // USB/Ethernet overhang + clearance
H = ceil_z + top_t;
lid_rib_h = 5;                                         // rib under the lid top that captures the front wall
mipi_top = pcb_front + mipi_h;
mipi_sel = mipi_port == "hdmi" ? mipi_bx[0] : mipi_bx[1];
z_conn = pi_z0 + mipi_sel;

// USB-C cutout (lid, USB side wall): overmold of the official 27 W PSU is
// 12 x 7 mm (VERIFIED, product brief) -> 13.5 x 8.5 opening
usbc_c = [pcb_front + usbc_cz, pmap(usbc_x, 0)[1]];   // [x, z]
usbc_cut = [8.5, 13.5];                               // [x, z]

// Lid screw blocks (3x M3 from under the floor).  GPIO side: one block just
// behind the front wall.  USB side: a "mid" block between the USB-C plug and
// the camera connector (the camera overhangs the USB-side wall, so a block
// under it could not pass the camera when the lid is lowered), and the back
// block in the back corner (behind the Pi).
blk_l = 8;  blk_w = 7;  blk_h = 8;
bblk_l = pi_standoff_h - 1.5;                          // back block depth (x)
mblk_l = 7;                                            // mid block depth (x)
mblk_x = usbc_c[0] + usbc_cut[0]/2 + 0.3;              // mid block back face: just in front of the USB-C plug

// fold: three vertical runs, UP (in front of the Ethernet jack) / DOWN / UP into the camera
fold_p = 2*fold_r + fpc_t;                             // run-to-run pitch
x_run1 = pcb_front + eth_jack_h + 1 + fpc_t/2;         // run 1 (Pi -> top fold), 1 mm in front of the Ethernet jack
x_run2 = x_run1 + fold_p;                              // run 2 (top fold -> bottom fold)
x_run3 = x_run2 + fold_p;                              // run 3 (bottom fold -> camera) = camera FPC plane
// stub: the camera connector must clear the Ethernet jack (beside it in z), the camera PCB the USB stack,
// the mid lid-screw block (below it, in the lid's drop path) and the heatsink / Active Cooler / PoE pins
cam_conn_back = is_fold ? x_run3 + fpc_off - cam_conn_t
              : max(pcb_front + eth_jack_h + 1, pcb_front + eth_h + 0.5 - cam_conn_t,
                    mblk_x + mblk_l + 0.5, pcb_front + max(cool_h, 8.5) + cool_clear);
cam_xb = cam_conn_back + cam_conn_t;                   // camera PCB back face
cam_xf = cam_xb + cam_t;
x_v = cam_xb - fpc_off;                                // vertical FPC run into the camera (from below)
// camera lower (connector) edge: as high as the lid allows, the lens housing 1 mm under the lid rib.
// Same for both cable modes and both MIPI ports.
cam_zb = ceil_z - lid_rib_h - 1 - (cam_lens_z + cam_housing/2);
cam_zt = cam_zb + cam_h;
cam_yc = y_usb - mipi_cy;
lens_z = cam_zb + cam_lens_z;
// the 90 deg bend UP out of the Pi connector.  stub: as large as fits both ways
cable_r = is_fold ? x_run1 - mipi_top - cable_straight_pi
        : min(x_v - mipi_top - cable_straight_pi, cam_zb - cable_straight_cam - z_conn);
cable_run_pi = (is_fold ? x_run1 : x_v) - mipi_top - cable_r;   // straight run out of the latch (>= cable_straight_pi)
cable_run_cam = cam_zb - z_conn - cable_r;             // stub: straight run up into the camera (>= cable_straight_cam)
tip_x = cam_xf + lens_len;
pocket_dp = window ? window_t + 0.2 : 0;
lens_gap = 0.5;
OL = tip_x + lens_gap + pocket_dp;                     // outer length (depth)
front_in = OL - front_t;
boss_len = front_in - cam_xf;
cable_path = fpc_in_pi + cable_run_pi + PI/2*cable_r + cable_run_cam + fpc_in_cam;
// fold: top fold just under the lid top; the bottom fold height takes up the length
fold_zt = ceil_z - 1 - fold_r - fpc_t;                 // top fold centre
fold_arc = PI*(fold_r + fpc_t/2);                      // length of one 180 deg fold
z_r1 = z_conn + cable_r;                               // fold: bottom of run 1 (end of the first bend)
// visible length = fold_fixed - 2*fold_zb  (run 2 and run 3 both end at the bottom fold)
fold_fixed = cable_run_pi + PI/2*cable_r + (fold_zt - z_r1) + 2*fold_arc + fold_zt + cam_zb;
fold_zb = (fold_fixed - (cable_len - fpc_in_pi - fpc_in_cam))/2;   // bottom fold centre
fold_len_max = fpc_in_pi + fpc_in_cam + fold_fixed - 2*(floor_t + 0.5 + fold_r + fpc_t);
fold_len_min = fpc_in_pi + fpc_in_cam + fold_fixed - 2*(cam_zb - 3 - fold_r - fpc_t);

pi_holes = [for (h = pi_holes_b) pmap(h[0], h[1])];    // [y, z]
cam_holes = [for (dy = [-cam_hole_dy, cam_hole_dy], hz = cam_hole_z) [cam_yc + dy, cam_zb + hz]];

// Floor features (case x, y)
sd_xy  = [pcb_back - sd_cx, pmap(0, sd_by)[0]];
btn_xy = [pcb_front + btn_cz, pmap(0, btn_by)[0]];
led_xy = [pcb_front + 0.8, pmap(0, led_by)[0]];

fblk_x = front_in - tol - blk_l;
lid_screws = [[fblk_x + blk_l/2, wall + blk_w/2],      // front, GPIO side
              [mblk_x + mblk_l/2, OW - wall - blk_w/2],  // mid, USB side
              [wall + bblk_l/2,  OW - wall - blk_w/2]];  // back, USB side

// RTC battery (official: ML-2020, 20 x 2.0 mm, JST-SH lead, adhesive pad)
bat_d = 20;  bat_t = 2.5;                              // incl. pad (ASSUMED)
bat_c = [wall + 1 + bat_d/2 + 0.5, pmap(30, 0)[1]];   // [x, z] on the USB-side wall

// Mount bolt position (for keep-out check)  [x, y, z]
bmz = back_mount_z < 0 ? H/2 : back_mount_z;
prong_tot = mount_prongs*prong_t + (mount_prongs-1)*prong_gap;
mnt_y = OW/2;  mnt_front = OL;                          // mount centre line / bottom-mount front face
q20_boss_l = 8;  q20_boss_d = 20;
// doubler pads: flat face sizes [across Y, along the wall]; 45 deg chamfered edges add mount_pad all round
pad_w = mount_pos == "quarter20" ? q20_boss_d + 4 : prong_tot + 2*prong_fillet + 6;   // flat face across Y
bpad_l = 2*prong_r + prong_gusset + 3;                                    // bottom pad flat face along X (from the front face)
bpad_z = mount_pos == "quarter20" ? [bmz - q20_boss_d/2 - 2, bmz + q20_boss_d/2 + 2]
       : [bmz - prong_r - 2, bmz + mount_hole_h + sqrt(2)*prong_r + 2];   // back pad flat face z range
back_off = style == "bio" ? bio_grow : 0;
mount_p = mount_pos == "bottom"    ? [OL - prong_r, OW/2, -mount_pad - mount_hole_h]
        : mount_pos == "back"      ? [-back_off - mount_pad - mount_hole_h, OW/2, bmz]
        : mount_pos == "quarter20" ? [-back_off - mount_pad - q20_boss_l, OW/2, bmz] : [-100, -100, -100];
// style="bio": the back face sits bio_grow further out (x = -back_off)

// ---- Wi-Fi antenna keep-out: (y, z) band in front of / behind the antenna ----
ko_p0 = pmap(ant_b[0], ant_b[3]);  ko_p1 = pmap(ant_b[2], ant_b[1]);
ko_y = [ko_p0[0], ko_p1[0]];  ko_z = [ko_p0[1], ko_p1[1]];
function in_ko(p, m=3) = p[1] > ko_y[0]-m && p[1] < ko_y[1]+m && p[2] > ko_z[0]-m && p[2] < ko_z[1]+m;
// metal we add ([x, y, z]); the Pi's own mounting holes are Raspberry Pi's design and are not checked
metal = concat([for (s = lid_screws) [s[0], s[1], floor_t + blk_h/2]], [mount_p],
               [for (c = cam_holes) [cam_xf, c[0], c[1]]]);
for (p = metal) assert(!in_ko(p), str("Fastener inside Wi-Fi keep-out at ", p));

// ---- sanity checks ----
assert(cable_r >= 3, str("Ribbon bend too tight: r = ", cable_r));
assert(cable_run_pi >= cable_straight_pi - 0.01, "No straight run out of the Pi connector");
assert(is_fold || cable_run_cam >= cable_straight_cam - 0.01, "No straight run into the camera connector");
// the first bend (centre bend_c, radius cable_r) passes over the PoE header: the ribbon at the header's
// lowest edge (or z_conn if higher) must stay 0.5 mm in front of the 8.5 mm pins
bend_c = [(is_fold ? x_run1 : x_v) - cable_r, z_conn + cable_r];
poe_z0 = max(pi_z0 + poe_b[0], z_conn);
poe_dx = poe_z0 >= bend_c[1] ? cable_r : sqrt(cable_r*cable_r - pow(bend_c[1] - poe_z0, 2));
assert(bend_c[0] + poe_dx - fpc_t/2 > pcb_front + 8.5 + 0.5, "Ribbon bend hits the PoE header");
// camera (connector edge down, high on the front wall) vs the Pi stack, the lid and the lid's rib
assert(cam_conn_back >= pcb_front + eth_jack_h + 1 - 0.01, "Camera connector hits the Ethernet jack");
assert(cam_xb >= pcb_front + eth_h + 0.5 - 0.01, "Camera PCB hits the USB stack");
assert(cam_conn_back >= pcb_front + max(cool_h, 8.5) + 0.5, "Camera connector hits the heatsink / PoE pins");
assert(cam_zt <= ceil_z - 0.5, "Camera PCB hits the lid top");
assert(lens_z + cam_housing/2 <= ceil_z - lid_rib_h - 0.5, "Lens housing hits the lid rib");
assert(mblk_x + mblk_l + 0.5 <= cam_conn_back, "Mid lid-screw block under the camera (the lid could not be lowered)");
assert(is_fold || cable_len >= cable_path - 1, str("cable_len too short; path needs ", cable_path, " mm"));
assert(is_fold || cable_len <= cable_path + 40, str("cable_len leaves ", cable_len - cable_path,
       " mm slack: too much to fold in (use cable=\"fold\" for 150/200 mm cables)"));
// fold cage checks
fold_y = [cam_yc - fpc_w/2, cam_yc + fpc_w/2];         // ribbon band across the case
assert(!is_fold || cable_len <= fold_len_max, str("cable_len ", cable_len, " too long for the fold cage (max ", fold_len_max, ")"));
assert(!is_fold || cable_len >= fold_len_min, str("cable_len ", cable_len, " too short for the fold cage (min ", fold_len_min, ")"));
assert(!is_fold || fold_r >= 2, "fold_r below 2 mm creases the ribbon");
assert(!is_fold || fold_y[0] - fen_clr - fen_t > ko_y[1] + 3, "Ribbon cage inside the Wi-Fi keep-out");
assert(!is_fold || x_run1 - fpc_t/2 >= pcb_front + eth_jack_h + 1 - 0.01, "Run 1 too close to the Ethernet jack");
assert(!is_fold || fold_zt - fold_r - fpc_t > z_r1 + 3, "No room for run 1 above the first bend");
assert(!is_fold || x_run2 + fpc_t/2 + 1 < cam_conn_back, "Run 2 rubs the camera connector");
assert(!is_fold || !rtc_battery || fold_y[1] + fen_clr + fen_t < OW - wall - bat_t - 0.3, "Ribbon cage hits the RTC battery");
assert(!is_fold || cam_zb - 0.6 > floor_t + 10, "No room for the lower cage below the camera");
assert(cam_zb > floor_t + blk_h + blk_w + 1, "Camera hits the front lid-screw block");
assert(pcb_front + eth_h + 1 < front_in, "USB/Ethernet stack hits the front wall");
assert(cooling != "active" || front_in - (pcb_front + ac_h) >= 5, "Less than 5 mm air gap above the Active Cooler fan");
assert(pi_standoff_h - 0.5 >= pi_back_h + 0.5, "pi_standoff_h too small for back-side parts");
assert(pi_standoff_h + wall - 0.8 >= (pi_fix == "insert" ? m25_insert_depth : 5.5), "Pi standoff too short for insert depth");
assert(blk_h - 0.8 >= m3_insert_depth, "Lid screw block too short for M3 insert");
assert(cam_fix != "insert" || boss_len + front_t - 1 >= m2_insert_depth, "Camera boss too short for M2 insert");
assert(wall + bblk_l < usbc_c[0] - usbc_cut[0]/2 - 0.3, "Back screw block blocks the USB-C plug");
assert(mblk_x >= usbc_c[0] + usbc_cut[0]/2 + 0.3 - 0.01, "Mid screw block blocks the USB-C plug");
assert(mblk_l - m3_insert_d >= 2.5, "Mid screw block too short for the M3 insert");
assert(!rtc_battery || bat_c[1] - bat_d/2 > floor_t + blk_h + blk_w + 0.5, "RTC battery sits on the mid screw block");
assert(norm([lid_screws[2][1] - pi_holes[0][0], 0]) >= m3_insert_d/2 + m25_insert_d/2 + 0.8, "Back M3 insert hits the Pi standoff insert");
// the camera connector (20 wide) stays inboard of the battery; only the PCB edge overhangs it
assert(!rtc_battery || cam_yc + cam_conn_w/2 < OW - wall - bat_t - 0.5, "RTC battery hits the camera connector");
assert(!rtc_battery || bat_c[0] + bat_d/2 + 0.5 < cam_xb || bat_c[1] + bat_d/2 < cam_zb || bat_c[1] - bat_d/2 > cam_zt,
       "RTC battery hits the camera PCB");
assert(!rtc_battery || y_usb + hdmi_over + 0.5 < OW - wall - bat_t, "RTC battery hits the micro-HDMI sockets");
assert(!rtc_battery || bat_c[1] - bat_d/2 > usbc_c[1] + usbc_cut[1]/2 + 1, "RTC battery overlaps the USB-C cutout");

// ---- branding (lid outer face; deboss, see branding/branding.scad) ----
brand_on = branding != "none";
brand_text = branding == "logo+text" && branding_face == "top";
brand_dims = trellis_badge_dims(branding_logo_h, branding_cap, "row", brand_text);   // [along Y or Z, along X]
brand_side_z = [floor_t + blk_h + blk_w, ceil_z - 34];          // GPIO wall: between the low and high vent rows
brand_c = branding_face == "top" ? [OL/2, OW/2] : [OL/2, (brand_side_z[0] + brand_side_z[1])/2];
if (brand_on && branding == "logo+text" && branding_face == "side")
    echo("BRANDING: the wordmark does not fit between the side vents; side = logo only");
assert(!brand_on || branding_face == "top" || branding_face == "side", "branding_face must be top or side");
assert(!brand_on || (branding_face == "top" ? top_t : wall) - branding_depth >= 1.6,
       "Branding deboss leaves less than 1.6 mm of wall");
assert(!brand_on || brand_dims[1] <= OL - 5, "Branding badge too tall for the face (depth)");
assert(!brand_on || branding_face != "top" || brand_dims[0] <= OW - 5, "Branding badge too wide for the lid top");
assert(!brand_on || branding_face != "top" || !usb_a_cutout, "usb_a_cutout opens the lid top under the badge: use branding_face=\"side\"");
assert(!brand_on || branding_face != "side" || cooling == "passive", "Active-cooling vents fill the side wall: use branding_face=\"top\"");
assert(!brand_on || branding_face != "side" || brand_dims[0] <= brand_side_z[1] - brand_side_z[0] - 3,
       "Branding logo does not fit between the side vent rows");

// Put a badge solid (face at z = 0, outward +Z, badge "up" = +Y) onto the lid.
// Up on the badge = toward the back (-X): upright when the case hangs lens-down.
module brand_place() {
    if (branding_face == "top")      // reads left-to-right along +Y
        translate([brand_c[0], brand_c[1], H]) rotate([0, 0, 90]) children();
    else                             // GPIO-side wall (y = 0), reads along +Z
        multmatrix([[0, -1, 0, brand_c[0]], [0, 0, -1, -bio_g], [1, 0, 0, brand_c[1]], [0, 0, 0, 1]]) children();
}
module brand_cut()   if (brand_on) brand_place() trellis_badge(branding_logo_h, branding_cap, "row", brand_text, "deboss", branding_depth);
module brand_inlay() if (brand_on) brand_place() trellis_badge(branding_logo_h, branding_cap, "row", brand_text, "inlay", branding_depth);

// mount checks
assert(prong_fillet >= 0 && prong_fillet <= mount_hole_h - prong_r - 0.3,
       "prong_fillet too big: the mating GoPro fingers' round ends would hit it");
assert(2*prong_fillet <= prong_gap - 0.6, "prong_fillet leaves no gap between the fingers");
assert(mount_pad >= 0 && ef_chamfer >= 0 && ef_chamfer <= 0.8, "mount_pad / ef_chamfer out of range");
assert(mount_pos != "bottom" || OW/2 + pad_w/2 + mount_pad < OW - wall - tol, "Bottom pad wider than the floor");
assert(mount_pos != "back" && mount_pos != "quarter20" || (bpad_z[0] - mount_pad > 0 && bpad_z[1] + mount_pad < H),
       "Back pad sticks out past the lid");

echo(str("TRELLIS CASE (Pi 5)  outer D x W x H = ", OL, " x ", OW, " x ", H, " mm (+",
         mount_pos == "bottom" ? str(mount_pad + mount_hole_h + prong_r, " mount below)")
       : mount_pos == "back" ? str(mount_pad + mount_hole_h + prong_r, " mount behind)")
       : mount_pos == "quarter20" ? str(mount_pad + q20_boss_l, " 1/4\"-20 boss behind)") : "0 mount)"));
if (!is_fold)
echo(str("  lens axis z = ", lens_z, "  camera boss length = ", boss_len, "  ribbon: ", cable_run_pi, " out, bend UP r = ", cable_r,
         ", ", cable_run_cam, " up  path = ", cable_path, " mm (slack with ", cable_len, " mm cable: ", cable_len - cable_path, ")"));
if (is_fold)
echo(str("  FOLD ", cable_len, " mm: lens z = ", lens_z, "  boss = ", boss_len, "  first bend (up) r = ", cable_r,
         "  folds r = ", fold_r, "  runs x = ", x_run1, " / ", x_run2, " / ", x_run3,
         "  top fold z = ", fold_zt, "  bottom fold z = ", fold_zb, " (outer ", fold_zb - fold_r - fpc_t, ")",
         "  cable range ", fold_len_min, "..", fold_len_max, " mm"));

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

// Horizontal cylinder along +X with a 45 deg teardrop point toward +Z
// (+Z in use faces the bed when the lid prints top-down).
module teardrop_x(d, h) {
    rotate([0,90,0]) linear_extrude(h) hull() {
        circle(d=d);
        translate([-d/2*sqrt(2), 0]) rotate(45) square(eps, center=true);
    }
}

// Rain-shedding vent slot through a side wall: inner opening is higher
// than the outer one (45 deg), so there is no line of sight and drips
// run outward.  45 deg slopes print without support either way up.
module vent_slot(x0, len, z0, hs, right=false) {
    yo = right ? OW + bio_g + 0.1 : -bio_g - 0.1;   // outer face (bio: grown wall)
    yi = right ? OW - wall - 0.1 : wall + 0.1;      // inner face
    hull() {
        translate([x0, yo, z0]) cube([len, 0.01, hs]);
        translate([x0, yi, z0 + wall_t + 0.2]) cube([len, 0.01, hs]);
    }
}

// GoPro fingers.  Plates normal to Y, centred on y = 0, bolt axis along Y.
module prongs(n) {
    tot = n*prong_t + (n-1)*prong_gap;
    for (i = [0:n-1])
        translate([0, -tot/2 + i*(prong_t + prong_gap) + prong_t, 0])
            rotate([90,0,0]) linear_extrude(prong_t) children();
}

// Bottom fingers: base on z=0 plane, hanging down; flat edge at u=+r lies on
// the print bed (front face).  Small 45 deg chamfer under the round end;
// in-plane gusset behind the back edge (faces up in print).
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
    if (mount_pos == "quarter20")
        translate([-mount_pad - q20_boss_l, mnt_y, bmz]) rotate([0,90,0]) linear_extrude(q20_boss_l + eps)
            hull() { circle(d=q20_boss_d); translate([-q20_boss_d/2*sqrt(2), 0]) square(eps, center=true); }   // point -> case +Z (toward the bed in print)
}
module q20_cut() {   // nut pocket from inside + bolt hole (teardrop point -> -Z = print-up)
    translate([-mount_pad - q20_boss_l + 2, mnt_y, bmz]) rotate([0,90,0]) linear_extrude(q20_boss_l + mount_pad + wall + back_off)
        hull() {   // hex pocket with a 45 deg roof (point -> -Z = print-up)
            circle(d=(q20_nut_af + 0.3)/cos(30), $fn=6);
            translate([(q20_nut_af + 0.3)/2*sqrt(2), 0]) square(eps, center=true);
        }
    translate([-mount_pad - q20_boss_l - 1, mnt_y, bmz]) rotate([0,90,0]) linear_extrude(q20_boss_l + 2)
        hull() { circle(d=q20_clear_d); translate([q20_clear_d/2*sqrt(2), 0]) square(eps, center=true); }
}

// =====================================================================
//  FOLD CAGE  (cable = "fold"; part of the body)
//  Two side fences outside the ribbon band, from the floor up to just under
//  the camera, tied to the front wall and the floor, each with a wedge lip
//  that reaches 1.5 mm over the ribbon edge behind run 2 (the rearmost run
//  below the Pi connector): it keeps the bottom fold and runs 2/3 in their
//  band and off the heatsink.  Nothing of the cage is at the camera's height
//  or behind it, so the camera still slides in from behind, and nothing is in
//  the path of the Pi, heatsink, Ethernet jack or lid screw blocks as the lid
//  is lowered.  Fences grow from the front wall, lips at 45 deg: printed
//  front face down without support.
// =====================================================================
fen_yl = [fold_y[0] - fen_clr - fen_t, fold_y[0] - fen_clr];   // GPIO-side fence
fen_yr = [fold_y[1] + fen_clr, fold_y[1] + fen_clr + fen_t];   // USB-C-side fence
x_lip2 = x_run2 - fpc_t/2 - 0.3 - lip_t;                       // lips behind run 2 (back face)
z_lo1 = cam_zb - 0.6;                                          // cage top
assert(!is_fold || x_lip2 > mblk_x + mblk_l + 0.5, "Fold cage hits the mid lid-screw block");
assert(!is_fold || x_lip2 > pcb_front + cool_h + 0.5, "Fold cage hits the heatsink envelope");

// plate normal to Y from y0 to y0+t, profile pts in (x, z)
module yplate(y0, t, pts) translate([0, y0 + t, 0]) rotate([90, 0, 0]) linear_extrude(t) polygon(pts);
// wedge lip on a fence face (y0, dir = +1 into +y / -1 into -y), back face at x0, z0..z1
module lip(x0, y0, dir, z0, z1)
    translate([0, 0, z0]) linear_extrude(z1 - z0)
        polygon([[x0, y0 - dir*eps], [x0, y0 + dir*lip_d], [x0 + lip_t, y0 + dir*(lip_d - lip_t)], [x0 + lip_t, y0 - dir*eps]]);

module fold_cage() {
    fl = floor_t - eps;  fx = front_in + eps;
    prof = [[x_lip2, fl], [fx, fl], [fx, z_lo1], [x_lip2, z_lo1]];
    yplate(fen_yl[0], fen_t, prof);
    yplate(fen_yr[0], fen_t, prof);
    for (s = [[fen_yl[1], +1], [fen_yr[0], -1]]) lip(x_lip2, s[0], s[1], fl, z_lo1);
}

// =====================================================================
//  FLOOR VENT LAYOUT  (keep-out rectangles [x0, y0, x1, y1])
// =====================================================================
floor_ko = concat(
    [for (s = lid_screws) [s[0]-5.5, s[1]-5.5, s[0]+5.5, s[1]+5.5]],
    [[sd_xy[0]-6, sd_xy[1]-8, sd_xy[0]+6, sd_xy[1]+8]],                    // SD slot + scoop
    [[btn_xy[0]-4, btn_xy[1]-5.5, btn_xy[0]+8, btn_xy[1]+5.5]],            // button (+ flexure)
    [[led_xy[0]-3, led_xy[1]-3, led_xy[0]+3, led_xy[1]+3]],
    mount_pos == "bottom" ? [[OL - bpad_l - mount_pad - 2, OW/2 - pad_w/2 - mount_pad - 2, OL + 1, OW/2 + pad_w/2 + mount_pad + 2]] : [],
    is_fold ? [[x_lip2 - 1, fen_yl[0] - 1, front_in, fen_yl[1] + lip_d + 1],      // fold cage feet
               [x_lip2 - 1, fen_yr[0] - lip_d - 1, front_in, fen_yr[1] + 1]] : [],
    [[front_in - 1.5, -1, OL + 1, OW + 1]]);
function hits(r, k) = r[0] < k[2] && r[2] > k[0] && r[1] < k[3] && r[3] > k[1];
function free(r) = len([for (k = floor_ko) if (hits(r, k)) 1]) == 0;
vent_l = 6;  vent_w = 2;
floor_vents = [for (vx = [wall + 1.5 : vent_l + 2.5 : front_in - 2 - vent_l],
                    vy = [wall + 4 : vent_w + 3 : OW - wall - 4 - vent_w])
                   let(r = [vx, vy, vx + vent_l, vy + vent_w]) if (free(r)) r];


// bio-inspired style (style="bio"): shell, vents, texture, root ribs.  Classic output is unchanged.
include <bio/bio.scad>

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
    tongue = [8, 6];                            // flex button tongue [x, y]
    // clip at the front face so the fingers end exactly flush (clean manifold)
    intersection() {
        translate([-1, -50, -50]) cube([OL + 1, OW + 100, H + 100]);
        difference() {
            union() {
                // floor plate (fits inside the lid walls)
                translate([wall + tol, fy0, 0]) cube([OL - wall - tol, fy1 - fy0, floor_t]);
                // front wall / camera bulkhead (fits inside lid sides, under lid top)
                translate([front_in, fy0, 0]) cube([front_t, fy1 - fy0, H - top_t - tol]);
                // camera bosses (horizontal in use, vertical when printed)
                for (c = cam_holes)
                    translate([cam_xf, c[0], c[1]]) rotate([0,90,0])
                        cylinder(d=boss_d, h=boss_len + eps);
                // flexure button nub
                if (pwr_button == "flex")
                    translate([btn_xy[0], btn_xy[1], floor_t - eps])
                        cylinder(d=3, h=max(0.1, pi_z0 - btn_protrude - floor_t - 0.3) + eps);
                // GoPro fingers on the bottom (pad + root fillets), flush with the front face
                if (mount_pos == "bottom") bottom_mount();
                // ribbon fold cage (long cable)
                if (is_fold) fold_cage();
                // bio: root collar + ribs under the floor, finger-root fillets, inner gusset
                bio_floor_structure();
                if (is_bio) bio_gusset();
            }
            // lens aperture: AF-barrel bore + 45 deg cone opening outward
            translate([front_in - 1, cam_yc, lens_z]) rotate([0,90,0]) cylinder(r=ap_min, h=front_t + 2);
            translate([OL - pocket_dp - (ap_out - ap_min), cam_yc, lens_z]) rotate([0,90,0])
                cylinder(r1=ap_min, r2=ap_out, h=ap_out - ap_min + eps);
            if (!window)
                translate([OL - eps, cam_yc, lens_z]) rotate([0,90,0]) cylinder(r=ap_out, h=1);
            if (window)
                translate([OL - pocket_dp, cam_yc, lens_z]) rotate([0,90,0]) cylinder(r=pocket_r, h=pocket_dp + 1);
            // camera screw holes
            for (c = cam_holes)
                translate([cam_xf - eps, c[0], c[1]]) rotate([0,90,0]) cylinder(d=cam_hd, h=cam_hdep);
            // lid screw clearance holes through the floor
            for (s = lid_screws) translate([s[0], s[1], -1]) cylinder(d=m3_clear_d, h=floor_t + 2);
            // microSD slot + thumbnail scoop under it (card tail ends inside the floor)
            translate([sd_xy[0] - 1.5, sd_xy[1] - 6.5, -1]) cube([3.0, 13, floor_t + 2]);
            hull() for (dx = [-2.5, 2.5], dy = [-4.5, 4.5])
                translate([sd_xy[0] + dx, sd_xy[1] + dy, -eps]) cylinder(r=2, h=1.2);
            // power button access
            if (pwr_button == "pin") {
                translate([btn_xy[0], btn_xy[1], -1]) cylinder(d=2.2, h=floor_t + 2);
                translate([btn_xy[0], btn_xy[1], -eps]) cylinder(d1=4.5, d2=2.2, h=1.1);
            }
            if (pwr_button == "flex") {
                // U-slot around a tongue anchored toward the front; tongue thinned to 1.2 mm
                tx0 = btn_xy[0] - 2;  ty0 = btn_xy[1] - tongue[1]/2;
                difference() {
                    translate([tx0 - 0.8, ty0 - 0.8, -1]) cube([tongue[0] + 0.8, tongue[1] + 1.6, floor_t + 2]);
                    translate([tx0, ty0, -2]) cube([tongue[0] + 1, tongue[1], floor_t + 4]);
                }
                translate([tx0, ty0, -1]) cube([tongue[0] - 2, tongue[1], 1 + floor_t - 1.2]);
            }
            // status LED window
            if (led_window) translate([led_xy[0], led_xy[1], -1]) cylinder(d=2.5, h=floor_t + 2);
            // floor vents (intake; also drain condensation; under the cooler fins = exhaust)
            if (vents && vpat != "slots") translate([0, 0, -1]) linear_extrude(floor_t + 2) bio_floor_vents2d();
            if (vents && vpat == "slots")
                for (r = floor_vents) translate([r[0], r[1], -1]) cube([r[2] - r[0], r[3] - r[1], floor_t + 2]);
        }
    }
}

// =====================================================================
//  LID  (top + back + sides, Pi standoffs, USB-C cutout, vents)
// =====================================================================
module lid() {
    pi_hd = pi_fix == "insert" ? m25_insert_d : m25_selftap_d;
    pi_hdep = pi_fix == "insert" ? m25_insert_depth : 5.5;
    l_hd = lid_fix == "insert" ? m3_insert_d : m3_selftap_d;
    l_hdep = min(lid_fix == "insert" ? m3_insert_depth : 7, blk_h - 0.8);
    so_d = pi_fix == "insert" ? 7 : 6;
    difference() {
        union() {
            difference() {
                if (is_bio) bio_envelope(); else rounded_box([OL, OW, H], corner_r);
                translate([wall, wall, -1]) cube([OL, OW - 2*wall, ceil_z + 1]);
            }
            // Pi standoffs on the back wall (teardrop: prints without support)
            for (p = pi_holes)
                translate([wall - eps, p[0], p[1]]) teardrop_x(so_d, pi_standoff_h + eps);
            // front (GPIO side) and mid (USB side) lid-screw blocks with 45 deg tops sloping to the side wall
            for (b = [[fblk_x, wall, blk_l], [mblk_x, OW - wall - blk_w, mblk_l]])
                hull() {
                    translate([b[0], b[1], floor_t]) cube([b[2], blk_w, blk_h]);
                    translate([b[0], b[1] < OW/2 ? wall - eps : OW - wall, floor_t])
                        cube([b[2], eps, blk_h + blk_w]);
                }
            // back lid-screw block (USB side) with 45 deg top sloping to the back wall
            hull() {
                translate([wall - eps, OW - wall - blk_w, floor_t]) cube([bblk_l, blk_w + eps, blk_h]);
                translate([wall - eps, OW - wall - blk_w, floor_t]) cube([eps, blk_w + eps, blk_h + bblk_l]);
            }
            // rib behind the top edge of the body's front wall
            translate([front_in - tol - 2, wall - eps, ceil_z - lid_rib_h]) cube([2, OW - 2*wall + 2*eps, lid_rib_h + eps]);
            // RTC battery locating ring (inner face of the USB-side wall), gap for the lead
            if (rtc_battery)
                translate([bat_c[0], OW - wall + eps, bat_c[1]]) rotate([90,0,0])
                    difference() {
                        cylinder(d=bat_d + 2.6, h=0.9);
                        translate([0,0,-1]) cylinder(d=bat_d + 0.8, h=3);
                        translate([-3, -bat_d, -1]) cube([6, bat_d/2, 3]);   // lead exit (down, toward J5)
                    }
            // GoPro fingers (or 1/4"-20 boss) on the back, on a doubler pad
            if (mount_pos == "back" || mount_pos == "quarter20") translate([-back_off, 0, 0]) back_mount();
            // bio: root ribs carrying the back-mount pad into the back wall
            bio_back_structure();
        }
        if (mount_pos == "quarter20") translate([-back_off, 0, 0]) q20_cut();
        // Pi screw holes
        for (p = pi_holes)
            translate([pcb_back - pi_hdep, p[0], p[1]]) rotate([0,90,0]) cylinder(d=pi_hd, h=pi_hdep + 1);
        // lid screw holes
        for (s = lid_screws) translate([s[0], s[1], floor_t - eps]) cylinder(d=l_hd, h=l_hdep);
        // Trellis Cam badge (deboss)
        brand_cut();
        // bio: leaf / Voronoi side vents and vein texture
        if (vents && vpat != "slots") bio_side_vents();
        bio_texture();
        // USB-C with overmold clearance (official 27 W PSU: 12 x 7 mm)
        y_cut(usbc_c[0], usbc_c[1], usbc_cut[0], usbc_cut[1], OW - wall - 1, wall_t + 2);
        // optional USB-A opening in the top over the outer USB 3.0 port
        if (usb_a_cutout) {
            u = pmap(stack_bx[1], usb3_by);
            if (is_bio) bio_usba_cut();
            else translate([pcb_front + usb_up_cz - 4.25, u[0] - 7.5, ceil_z - 1]) cube([8.5, 15, top_t + 2]);
        }
        // side vents (45 deg).  low = intake, high = exhaust (chimney); mid rows
        // over the fan for the Active Cooler.  Rows dodge the USB-C cutout,
        // the RTC battery and the screw blocks.
        if (vents && vpat == "slots") {
            lows  = [4.5, 10.5];
            mids  = cooling == "active" ? [32, 38, 44, 50, 56] : [];
            highs = [for (i = [0:4]) ceil_z - 34 + 6*i];
            for (right = [false, true], z0 = concat(lows, mids, highs),
                 vx = [wall + 1.5 : 7.5 : (z0 < floor_t + blk_h + blk_w + 1 ? fblk_x - 6.5 : front_in - tol - 7)]) {
                xr = [vx, vx + 6];  zr = [z0, z0 + 1.8 + wall + 0.2];
                in_usbc = right && xr[1] > usbc_c[0] - usbc_cut[0]/2 - 2 && xr[0] < usbc_c[0] + usbc_cut[0]/2 + 2
                                && zr[1] > usbc_c[1] - usbc_cut[1]/2 - 2 && zr[0] < usbc_c[1] + usbc_cut[1]/2 + 2;
                in_bat = right && rtc_battery && xr[0] < bat_c[0] + bat_d/2 + 2
                               && zr[1] > bat_c[1] - bat_d/2 - 2 && zr[0] < bat_c[1] + bat_d/2 + 2;
                in_blk = right && zr[0] < floor_t + blk_h + bblk_l + 1 && xr[0] < wall + bblk_l + 1;
                in_mblk = right && zr[0] < floor_t + blk_h + blk_w + 1 && xr[1] > mblk_x - 1 && xr[0] < mblk_x + mblk_l + 1;
                if (!in_usbc && !in_bat && !in_blk && !in_mblk) vent_slot(vx, 6, z0, 1.8, right);
            }
        }
    }
}

// =====================================================================
//  PLACEHOLDERS (assembly view only)
// =====================================================================
// box on the component face: Pi rect [bx0, by0, bx1, by1], height h above the PCB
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
    pbox([stack_bx[0], 1.2, stack_bx[1], 18.2], 13.5);                        // Ethernet
    pbox([stack_bx[0], 20.5, stack_bx[1], 37.7], eth_h, "RoyalBlue");          // USB 3
    pbox([stack_bx[0], 38.5, stack_bx[1], 55.5], eth_h);                       // USB 2
    pbox(gpio_b, 8.5, "Black");
    pbox(poe_b, 8.5, "Black");
    pbox(fan_b, 4.3, "Ivory");
    pbox(pcie_b, 2.5, "Tan");
    pbox([-btn_protrude, btn_by - 1.5, 3.5, btn_by + 1.5], 3.5, "White");      // power button
    pbox([-0.3, led_by - 0.8, 1.5, led_by + 0.8], 1.2, "Lime");                // LED
    // microSD card on the back side
    c = pmap(-sd_protrude, sd_by + 5.5);
    color("Black") translate([pcb_back - sd_cx - 0.4, c[0], c[1]]) cube([0.8, 11, 15]);
    // cooling
    if (cooling == "active") {
        pbox(ac_b, ac_h - 1, "LightSteelBlue");
        pbox(ac_fan_b, 0.6, "DimGray", pcb_front + ac_h - 1);
    } else pbox(hs_b, hs_h, "LightSteelBlue");
    // RTC battery on the wall
    if (rtc_battery)
        color("Silver") translate([bat_c[0], OW - wall - 1, bat_c[1]]) rotate([90,0,0]) cylinder(d=bat_d, h=bat_t - 0.5);
}

module cam_placeholder() {
    color("RoyalBlue") translate([cam_xb, cam_yc - cam_w/2, cam_zb]) cube([cam_t, cam_w, cam_h]);
    color("DimGray") translate([cam_xf, cam_yc - cam_housing/2, lens_z - cam_housing/2])
        cube([housing_dp, cam_housing, cam_housing]);
    color("Black") translate([cam_xf + housing_dp, cam_yc, lens_z]) rotate([0,90,0])
        cylinder(d=nose_d - 0.5, h=lens_len - housing_dp);
    color("Beige") translate([cam_xb - cam_conn_t, cam_yc - cam_conn_w/2, cam_zb])   // connector edge DOWN
        cube([cam_conn_t, cam_conn_w, cam_conn_h]);
}

// arc of ribbon in the (x, z) plane: centre (cx, cz), centre-line radius r, angles from +X toward +Z
module rib_arc(cx, cz, r, a0, a1, w, t)
    translate([cx, cam_yc, cz]) rotate([90, 0, 0]) rotate([0, 0, a0])
        rotate_extrude(angle=a1 - a0) translate([r - t/2, -w/2]) square([t, w]);
module rib_run(x, z0, z1, w, t) translate([x - t/2, cam_yc - w/2, min(z0, z1)]) cube([t, w, abs(z1 - z0)]);

module ribbon_fold(w=fpc_w, t=0.3) {
    x0 = mipi_top - 3;  x1 = mipi_top + cable_run_pi;  rc = fold_r + fpc_t/2;
    color("Orange") {
        translate([x0, cam_yc - w/2, z_conn - t/2]) cube([x1 - x0, w, t]);
        rib_arc(x1, z_conn + cable_r, cable_r, -90, 0, w, t);          // out of the Pi connector, bend UP
        rib_run(x_run1, z_r1, fold_zt, w, t);                          // run 1 up (in front of the Ethernet jack)
        rib_arc(x_run1 + rc, fold_zt, rc, 0, 180, w, t);               // top fold
        rib_run(x_run2, fold_zt, fold_zb, w, t);                       // run 2 down
        rib_arc(x_run2 + rc, fold_zb, rc, 180, 360, w, t);             // bottom fold
        rib_run(x_run3, fold_zb, cam_zb + 3, w, t);                    // run 3 up into the camera (from below)
    }
}

module ribbon(w=14, t=0.3) if (is_fold) ribbon_fold(t=t); else ribbon_stub(w, t);
module ribbon_stub(w=14, t=0.3) {
    x0 = mipi_top - 3;  x1 = mipi_top + cable_run_pi;
    color("Orange") {
        translate([x0, cam_yc - w/2, z_conn - t/2]) cube([x1 - x0, w, t]);
        rib_arc(x1, z_conn + cable_r, cable_r, -90, 0, w, t);          // bend UP
        rib_run(x_v, z_conn + cable_r, cam_zb + 3, w, t);              // straight up into the camera
    }
}

module cut(col="DimGray") {   // assembly cutaway at the lens axis (removes the USB-C side)
    if (cutaway) intersection() { children(); color(col) translate([-50, -50, -50]) cube([300, cam_yc + 50, 300]); }
    else children();
}

// 2D slice of the children at y = cam_yc, laid flat in (x, z) for the section view
module sl(c, dz=0) color(c) translate([0, 0, dz]) linear_extrude(0.1)
    projection(cut=true) rotate([-90, 0, 0]) translate([0, -cam_yc, 0]) children();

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
    // second-colour insert that exactly fills the badge deboss; same print orientation as the lid
    if (print_orient) translate([0, OW, H]) rotate([180, 0, 0]) brand_inlay();
    else brand_inlay();
} else if (part == "section") {
    // true 2D section through the lens axis (plane y = cam_yc), seen from the
    // USB-C side: X (front) to the right, Z up.  For preview_section.png.
    sl("Gainsboro") body();
    sl("SteelBlue") lid();
    sl("ForestGreen", 0.2) pi_placeholder();
    sl("RoyalBlue", 0.3) cam_placeholder();
    sl("Orange", 0.4) ribbon(t=0.6);
    color("Red", 0.35) translate([pcb_back - 2, ko_z[0], -0.5]) cube([8, ko_z[1] - ko_z[0], 0.4]);
    color("Black") translate([0, 0, 1]) {
        translate([OL + 3, lens_z - 1.5]) text("lens", size=3);
        translate([OL + 3, cam_zb + 1]) text("camera: FPC connector DOWN (upright, no flip)", size=2.4);
        if (!is_fold) translate([OL + 3, z_conn + cable_r - 2]) text(str("ribbon: one 90 deg bend UP r=", cable_r), size=2.4);
        if (is_fold) {
            translate([OL + 3, fold_zt]) text(str("top fold r=", fold_r), size=2.4);
            translate([OL + 3, z_conn - 12]) text(str(cable_len, " mm ribbon: Z-fold, 3 runs (up/down/up)"), size=2.4);
            translate([OL + 3, max(fold_zb, 3)]) text(str("bottom fold r=", fold_r, " (rolls with length)"), size=2.4);
            translate([OL + 3, 32]) text("cage fences + lips (body)", size=2.4);
        }
        translate([OL + 3, z_conn - 4]) text("Pi 5 MIPI (top-entry)", size=2.4);
        translate([OL + 3, lens_z - 8]) text("USB / Ethernet (covered)", size=2.4);
        translate([OL + 3, pi_z0 + 20]) text(cooling == "active" ? "Active Cooler" : "passive heatsink envelope", size=2.4);
        translate([OL + 3, 2]) text("microSD slot + button/LED in floor", size=2.4);
        translate([-24, pi_z0 + 45]) text("Pi 5", size=4);
        translate([-24, pi_z0 + 39]) text("(vertical)", size=2.4);
    }
} else {
    cut("Gray") color("LightGray", xray ? 0.3 : 1) body();
    translate([0, 0, explode]) {
        cut("SteelBlue") color("SteelBlue", xray ? 0.22 : explode > 0 || cutaway ? 1 : 0.35) lid();
        cut() pi_placeholder();
        if (show_keepout)
            color("Red", 0.3) translate([pcb_back - 2, ko_y[0], ko_z[0]])
                cube([8, ko_y[1] - ko_y[0], ko_z[1] - ko_z[0]]);
    }
    cut("RoyalBlue") cam_placeholder();
    if (explode == 0) cut("Orange") ribbon();
}
