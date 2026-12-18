// =====================================================================
//  Trellis Cam -- animated case assembly (exploded-view storyboard)
//  OpenSCAD 2021.01+.  Driven by make_video.py; see storyboard.md.
// ---------------------------------------------------------------------
//  The REAL case model is included: make_video.py copies
//  hardware/case/trellis_case.scad to cache/case_lib.scad with only its
//  top-level OUTPUT block removed (the .scad draws an assembly at top
//  level, so a plain include/use would either draw it or lose the -D
//  overrides).  All dimensions, positions, the placeholder boards
//  (pbox, cam_placeholder) and the ribbon geometry come from it.
//  Body / lid are pre-rendered to cache/*.stl once per geometry version
//  (OpenCSG preview of the raw CSG with all its vents is slow and
//  z-fights); set body_stl = "" to use the live modules instead.
//
//  Variables (pass with -D):
//    scene  1..21   storyboard scene        t  0..1  progress in the scene
//    cam_variant="wide" cable="fold" cable_len=200 usb_a_cutout=true
//    branding_face="side" style="bio"                       -> the case
//    body_stl, lid_stl, inlay_stl   STL paths (relative to this file or absolute)
//    body_po, lid_po   true = that STL is a deliverable in PRINT orientation
//                      (hardware/case/*.stl); it is turned back here
//  In the OpenSCAD GUI: run make_video.py once (creates the cache), then
//  View > Animate with scene set below; t follows $t.
// =====================================================================
include <cache/case_lib.scad>

scene = 10;
t = $t;
draft = false;
body_stl = "";
lid_stl = "";
inlay_stl = "";
body_po = false;
lid_po = false;
torque_note = "finger-tight";

$fn = 36;    // (the case model sets $fn = 48; this later assignment wins)

// ---------------------------------------------------------------- timing
function clamp01(x) = max(0, min(1, x));
function seg(x, a, b) = clamp01((x - a) / (b - a));
function ease(x) = x * x * (3 - 2 * x);
function es(x, a, b) = ease(seg(x, a, b));
function lerp(a, b, u) = a + (b - a) * u;

// ---------------------------------------------------------------- colours
C_BODY  = "Gainsboro";
C_LID   = [0.27, 0.51, 0.71];            // SteelBlue
C_BRASS = [0.80, 0.62, 0.22];
C_STEEL = [0.70, 0.72, 0.75];
C_RIB   = [0.95, 0.55, 0.10];
C_GOLD  = [1.00, 0.80, 0.15];
C_HS    = [0.42, 0.45, 0.50];
C_MOUNT = [0.16, 0.16, 0.17];
C_HI    = [0.90, 0.10, 0.10];            // arrows / highlight

E_UP = 60;                                // lid held this high while the camera goes in / Z is formed

// ---------------------------------------------------------------- helpers
// rotation that maps +Z onto an axis-aligned unit vector a
function rz2(a) = a[0] > 0.5 ? [0, 90, 0] : a[0] < -0.5 ? [0, -90, 0] :
                  a[1] > 0.5 ? [-90, 0, 0] : a[1] < -0.5 ? [90, 0, 0] :
                  a[2] < -0.5 ? [180, 0, 0] : [0, 0, 0];

module about(p, r) translate(p) rotate(r) translate(-p) children();

module arrow(from, dir, len = 14, col = C_HI) {
    color(col) translate(from) rotate(rz2(dir)) {
        cylinder(d = 1.6, h = len - 4);
        translate([0, 0, len - 4]) cylinder(d1 = 4.2, d2 = 0, h = 4);
    }
}

// ---------------------------------------------------------------- case parts
// inverse of the OUTPUT block's print orientation: body = translate([0,0,OL]) rotate([0,90,0]),
// lid = translate([0,OW,H]) rotate([180,0,0])
module body_part(a = 1) {
    color(C_BODY, a) if (body_stl == "") body();
        else if (body_po) rotate([0, -90, 0]) translate([0, 0, -OL]) import(body_stl, convexity = 6);
        else import(body_stl, convexity = 6);
}
module lid_part(a = 1) {
    color(C_LID, a) if (lid_stl == "") lid();
        else if (lid_po) rotate([180, 0, 0]) translate([0, -OW, -H]) import(lid_stl, convexity = 6);
        else import(lid_stl, convexity = 6);
    if (inlay_stl != "") color([0.18, 0.56, 0.27], max(a, 0.6)) import(inlay_stl, convexity = 4);
}

// Pi 5 without cooling / card / battery (same boxes as pi_placeholder() in the case model)
module pi_board() {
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
    // SoC (under the heatsink)
    pbox([22, 20, 37, 35], 1.2, "DimGray");
    // CAM/DISP flap: drawn on the Ethernet side of the connector, so that "contacts away from the flap"
    // (Raspberry Pi's rule) puts them on the -z face, which is what delivers the camera connector edge
    // DOWN with a same-side cable, as on the prototype (hardware/case/README.md, Contacts and cable orientation)
    pbox([mipi_bx[1] + 0.6, mipi_by[0], mipi_bx[1] + 1.5, mipi_by[1]], mipi_h + 0.3, "Black");
}
module heatsink() {
    a = pmap(hs_b[0], hs_b[3]);  b = pmap(hs_b[2], hs_b[1]);
    hh = hs_h - 2;                                   // a typical clip-on, under the 10 mm envelope
    color(C_HS) {
        translate([pcb_front, a[0] + 4, a[1] + 4]) cube([2, b[0] - a[0] - 8, b[1] - a[1] - 8]);
        for (z = [a[1] + 4 : 3.2 : b[1] - 5])
            translate([pcb_front + 2, a[0] + 4, z]) cube([hh - 2, b[0] - a[0] - 8, 1.1]);
    }
}
module sd_card() {
    c = pmap(-sd_protrude, sd_by + 5.5);
    color("MidnightBlue") translate([pcb_back - sd_cx - 0.4, c[0], c[1]]) cube([0.8, 11, 15]);
    color("White") translate([pcb_back - sd_cx - 0.5, c[0] + 2, c[1] + 4]) cube([0.1, 7, 8]);
}
module rtc_cell() {
    color("Silver") translate([bat_c[0], OW - wall - 1, bat_c[1]]) rotate([90, 0, 0]) cylinder(d = bat_d, h = bat_t - 0.5);
    color("Khaki") translate([bat_c[0], OW - wall - 1 - (bat_t - 0.5), bat_c[1]]) rotate([90, 0, 0]) cylinder(d = bat_d - 4, h = 0.1);
}
module rtc_lead() {   // from the cell down to J5
    j = pmap(bat_b[0], bat_b[1]);
    color("Red") hull() {
        translate([bat_c[0], OW - wall - 2.5, bat_c[1] - bat_d/2 + 1]) sphere(d = 1.2, $fn = 8);
        translate([pcb_front + 3, j[0], j[1] + 1]) sphere(d = 1.2, $fn = 8);
    }
}

// ---------------------------------------------------------------- fasteners
module insert_part(d, L) {        // no CSG difference: keeps the OpenCSG preview fast
    color(C_BRASS) cylinder(d = d, h = L);
    color([0.55, 0.42, 0.12]) for (z = [L * 0.3, L * 0.7]) translate([0, 0, z]) cylinder(d = d + 0.15, h = 0.45);
    color([0.25, 0.2, 0.08]) translate([0, 0, L - 0.02]) cylinder(d = d * 0.55, h = 0.06);   // thread bore
    color([0.25, 0.2, 0.08]) translate([0, 0, -0.04]) cylinder(d = d * 0.55, h = 0.06);
}
// shaft along +Z from the bearing face (z = 0); head below
module screw_part(d, L, hd, hh, spin = 0, button = false) rotate([0, 0, spin]) {
    color(C_STEEL) {
        cylinder(d = d * 0.92, h = L);
        translate([0, 0, -hh]) if (button) cylinder(d1 = hd * 0.6, d2 = hd, h = hh); else cylinder(d = hd, h = hh);
    }
    color("DimGray") translate([-hd * 0.35, -d * 0.18, -hh - 0.05]) cube([hd * 0.7, d * 0.36, hh * 0.5]);   // drive slot
}
// soldering iron, tip at the origin pointing -Z
module iron(glow = 0) {
    color([0.75, 0.75, 0.78]) { cylinder(d1 = 1.6, d2 = 4, h = 8); translate([0, 0, 8]) cylinder(d = 4, h = 30); }
    color([0.12, 0.12, 0.12]) translate([0, 0, 38]) cylinder(d = 12, h = 50);
    if (glow > 0) color([1, 0.3, 0.05], 0.45 * glow) translate([0, 0, -0.5]) cylinder(d1 = 4, d2 = 7, h = 6);
}

// press a set of inserts with the iron.  mouths: hole mouth points; ax: into the hole
module press_inserts(mouths, ax, d, L, u) {
    n = len(mouths);
    for (i = [0 : n - 1]) {
        drop = es(u, 0.0 + 0.03 * i, 0.15 + 0.03 * i);              // inserts set onto the holes
        a = 0.18 + 0.82 * i / n;  b = 0.18 + 0.82 * (i + 1) / n;
        pin = es(u, lerp(a, b, 0.3), lerp(a, b, 0.75));              // pressed in
        off = (1 - drop) * 18 + (1 - pin) * L * 0.8;
        if (drop > 0) translate(mouths[i] - ax * off) rotate(rz2(ax)) insert_part(d, L);
    }
    // iron: hover over the current hole, press, lift
    k = min(n - 1, floor(clamp01((u - 0.18) / 0.82) * n));
    a = 0.18 + 0.82 * k / n;  b = 0.18 + 0.82 * (k + 1) / n;
    prev = k == 0 ? mouths[0] - ax * 40 : mouths[k - 1];
    p = lerp(prev, mouths[k], es(u, a, lerp(a, b, 0.25)));
    lift = (1 - es(u, lerp(a, b, 0.25), lerp(a, b, 0.4))) * 12 + es(u, lerp(a, b, 0.8), b) * 12;
    depth = (1 - es(u, lerp(a, b, 0.3), lerp(a, b, 0.75))) * L * 0.8;
    if (u > 0.12 && u < 0.995) translate(p - ax * (lift + depth)) rotate(rz2(-ax)) iron(glow = 1);
}

// installed inserts (for later scenes)
cam_mouths = [for (c = cam_holes) [cam_xf, c[0], c[1]]];
pi_mouths  = [for (p = pi_holes) [pcb_back, p[0], p[1]]];
lid_mouths = [for (s = lid_screws) [s[0], s[1], floor_t]];
module inserts_cam() for (m = cam_mouths) translate(m) rotate(rz2([1, 0, 0])) insert_part(3.6, 4);
module inserts_lid() {
    for (m = pi_mouths) translate(m) rotate(rz2([-1, 0, 0])) insert_part(4.6, 5.7);
    for (m = lid_mouths) translate(m) rotate(rz2([0, 0, 1])) insert_part(4.6, 5.7);
}

// fastener sets; k = 0 (out, waiting) .. 1 (seated); off = start distance
module screws_set(pts, ax, d, L, hd, hh, k, off = 22, button = false)
    for (i = [0 : len(pts) - 1]) {
        ki = es(k, 0.12 * i, 0.12 * i + 1 - 0.12 * (len(pts) - 1));
        translate(pts[i] - ax * ((1 - ki) * off)) rotate(rz2(ax)) screw_part(d, L, hd, hh, spin = -ki * 900, button = button);
    }
module screws_cam(k, off = 22) screws_set([for (c = cam_holes) [cam_xb, c[0], c[1]]], [1, 0, 0], 2, 5, 3.8, 1.6, k, off);
module screws_pi(k, off = 22)  screws_set([for (p = pi_holes) [pcb_front, p[0], p[1]]], [-1, 0, 0], 2.5, 6, 4.5, 1.8, k, off);
module screws_lid(k, off = 26) screws_set([for (s = lid_screws) [s[0], s[1], 0]], [0, 0, 1], 3, 8, 5.7, 1.65, k, off, true);

// ---------------------------------------------------------------- ribbon (2D path in the x-z plane at y = cam_yc)
rc = fold_r + fpc_t / 2;
function arc_pts(cx, cz, r, a0, a1, n = 14) = [for (i = [0 : n]) [cx + r * cos(a0 + (a1 - a0) * i / n), cz + r * sin(a0 + (a1 - a0) * i / n)]];
// Z-fold as in the case model (ribbon_fold): out of the Pi, bend UP, run 1 up, top fold, run 2 down,
// bottom fold, run 3 up into the camera connector from below (connector edge DOWN).
// With the lid E mm above its seat the top fold rides up with it (run 1 unchanged), so the bottom
// fold rides E/2 higher: lowering the lid rolls it down.
cam_in = cam_zb + 3;                       // ribbon end, inside the camera connector
function fold_path(E) = let(x1 = mipi_top + cable_straight_pi, zc = z_conn + E, zt = fold_zt + E, zb = fold_zb + E / 2)
    concat([[mipi_top - 3, zc]], arc_pts(x1, zc + cable_r, cable_r, 270, 360),
           arc_pts(x_run1 + rc, zt, rc, 180, 0), arc_pts(x_run2 + rc, zb, rc, 180, 360),
           [[x_run3, cam_in]]);
function bez(p0, p1, p2, p3, u) = pow(1 - u, 3) * p0 + 3 * pow(1 - u, 2) * u * p1 + 3 * (1 - u) * u * u * p2 + pow(u, 3) * p3;
// unfolded: out of the Pi, one bend up, then a loose loop down and round, up into the camera from below
// (camera offset dx, cable end offset dz)
function loose_path(E, dx = 0, dz = 0) = let(x1 = mipi_top + cable_straight_pi, zc = z_conn + E,
        q = [x_run1, zc + cable_r], c = [x_run3 + dx, cam_in + dz])
    concat([[mipi_top - 3, zc]], arc_pts(x1, zc + cable_r, cable_r, 270, 360, 10),
           [for (i = [1 : 40]) bez(q, q + [0, 45], c + [-10, -80], c, i / 40)]);
function cum(p) = [for (i = 0, acc = 0; i < len(p); acc = acc + (i < len(p) - 1 ? norm(p[i + 1] - p[i]) : 0), i = i + 1) acc];
function fseg(c, s, i = 0) = (i >= len(c) - 2 || c[i + 1] >= s) ? i : fseg(c, s, i + 1);
function resample(p, n = 140) = let(c = cum(p), L = c[len(c) - 1])
    [for (k = [0 : n - 1]) let(s = L * k / (n - 1), i = fseg(c, s), u = (s - c[i]) / max(1e-6, c[i + 1] - c[i])) p[i] + (p[i + 1] - p[i]) * u];
function lerp_pts(a, b, u) = [for (i = [0 : len(a) - 1]) a[i] + (b[i] - a[i]) * u];

module ribbon_pts(p, th = 0.9, w = fpc_w) {   // drawn 0.9 thick (real ~0.3) so it reads on screen
    n = len(p);
    nn = [for (i = [0 : n - 1]) let(tg = p[min(i + 1, n - 1)] - p[max(i - 1, 0)], l = max(1e-6, norm(tg))) [-tg[1], tg[0]] / l * th / 2];
    color(C_RIB) translate([0, cam_yc + w / 2, 0]) rotate([90, 0, 0]) linear_extrude(w)
        polygon(concat([for (i = [0 : n - 1]) p[i] + nn[i]], [for (i = [n - 1 : -1 : 0]) p[i] - nn[i]]));
    // gold contacts at both ends (same-side cable): Pi end on the face away from the flap (-z),
    // camera end on the face toward the camera PCB (+x), at the top of the up-going end
    color(C_GOLD) {
        translate([p[0][0], cam_yc - 5.5, p[0][1] - th / 2 - 0.12]) cube([4, 11, 0.12]);
        translate([p[n - 1][0] + th / 2, cam_yc - 7.5, p[n - 1][1] - 4]) cube([0.12, 15, 4]);
    }
}
// short loose tail out of the Pi (before the camera is connected)
module ribbon_tail(E = 0, len_ = 45) ribbon_pts([[mipi_top - 3, z_conn + E], [mipi_top + len_, z_conn + E]]);

// ---------------------------------------------------------------- GoPro buckle + M5 thumb screw (bolt axis along Y)
// Back mount: the case's 2 fingers stick out of the lid's back face (-X); the 3-prong
// buckle comes in from behind, its base further out on -X.
module gopro_mount() {
    p = mount_p;
    gap = prong_gap;  tt = prong_t;
    ys = [-(prong_tot / 2 + 0.1 + tt), -tt / 2, prong_tot / 2 + 0.1];   // 3 fingers interleaving the case's 2
    color(C_MOUNT) {
        for (y0 = ys) translate([p[0], p[1] + y0 + tt, p[2]]) rotate([90, 0, 0]) linear_extrude(tt)
            difference() {
                hull() { circle(r = prong_r); translate([-20, -prong_r]) square([1, 2 * prong_r]); }
                circle(d = mount_hole_d);
            }
        translate([p[0] - 26, p[1] - 15, p[2] - 11]) cube([6, 30, 22]);         // base (to the clamp / arm)
    }
}
module thumb_screw(spin = 0) {      // head on the +Y side
    p = mount_p;
    translate([p[0], p[1] + prong_tot / 2 + 0.1 + prong_t, p[2]]) rotate([-90, 0, 0]) rotate([0, 0, spin]) {
        color(C_STEEL) translate([0, 0, -22]) cylinder(d = 4.8, h = 23);
        color([0.1, 0.1, 0.1]) translate([0, 0, 0.5]) hull() for (s = [-1, 1]) translate([s * 6, 0, 0]) cylinder(r = 4.5, h = 5);
    }
}
module m5_nut() {
    p = mount_p;
    color(C_STEEL) translate([p[0], p[1] - (prong_tot / 2 + 0.1 + prong_t), p[2]]) rotate([90, 0, 0]) cylinder(d = 9.2, h = 4, $fn = 6);
}

// ---------------------------------------------------------------- USB stick, strip label, hang tag (stand-ins)
// outer USB 3.0 port mouth (upper port of the blue stack), as bio_usba_2d() centres the lid opening
usb_m = [pcb_front + usb_up_cz, pmap(stack_bx[1], usb3_by)[0], pmap(stack_bx[1], usb3_by)[1]];
module usb_stick(lift = 0) translate(usb_m + [0, 0, lift]) {   // SanDisk Ultra Fit-size nub, 14.3 x 4.9 x 15.9 out of the port
    color(C_STEEL) translate([-2.25, -6, -11.5]) cube([4.5, 12, 11.5]);               // USB-A plug, in the port
    color([0.13, 0.13, 0.15]) translate([-2.45, -7.15, 0]) cube([4.9, 14.3, 15.9]);
    color([0.85, 0.12, 0.12]) translate([-2.5, -5, 12]) cube([0.1, 10, 2.5]);        // red band = "it's the stick"
}
// 58 x 15 mm strip label on the lid top, centred across the width, between the USB-A opening
// (incl. its flare) and the front (lens) edge; bottom edge toward the lens.  Blank stand-in:
// grey bars for the text, a square for the QR.  Nothing secret is drawn.
strip_x = (usb_m[0] + bio_usba[0] / 2 + bio_usba_f + OL - 1) / 2;
module strip_label() translate([strip_x, OW / 2, H]) {
    color("White") translate([-7.5, -29, 0]) cube([15, 58, 0.25]);
    color([0.15, 0.15, 0.15]) translate([-6.5, 14, 0.2]) cube([13, 13, 0.1]);          // QR stand-in at the right end
    color([0.35, 0.35, 0.35]) for (i = [0 : 2]) translate([3.5 - i * 4.2, -26, 0.2]) cube([2.2, 34 - i * 8, 0.1]);
    color(GREEN_T) translate([-7.5, -29, 0.2]) cube([15, 1.6, 0.1]);
}
GREEN_T = [0.18, 0.56, 0.27];
// 50 x 85 mm hang tag in the X-Z plane, hole (d 5) at the top centre; origin = hole centre
module hang_tag() {
    color("White") difference() {
        translate([-25, 0, -80]) cube([50, 0.5, 85]);
        translate([0, -1, 0]) rotate([-90, 0, 0]) cylinder(d = 5, h = 3);
    }
    color(GREEN_T) translate([-25, -0.1, -18]) cube([50, 0.1, 9]);                     // header band
    color([0.15, 0.15, 0.15]) translate([-12, -0.1, -48]) cube([24, 0.1, 24]);          // QR stand-in
    color([0.4, 0.4, 0.4]) for (i = [0 : 4]) translate([-20, -0.1, -56 - i * 5.5]) cube([40 - (i % 2) * 12, 0.1, 1.6]);
}

// ---------------------------------------------------------------- composite states
module pi_group(off = [0, 0, 0], hs = 1, card = 0, screws_k = -1, tail = false)
    translate(off) {
        pi_board();
        if (hs > 0) heatsink();
        if (card > 0) sd_card();
        if (screws_k >= 0) screws_pi(screws_k);
        if (tail) ribbon_tail();
    }
module camera_at(dx = 0) translate([dx, 0, 0]) cam_placeholder();

// cut away the GPIO side (y < cut_y) of the shells, to see the ribbon cage from that side
cut_y = cam_yc - fpc_w / 2 - 0.3;
module gpio_cut(on = true) {
    if (on) intersection() { children(); translate([-100, cut_y, -100]) cube([400, 300, 400]); }
    else children();
}

// =====================================================================
//  SCENES
//  Translucent parts are drawn LAST: OpenCSG writes depth for them, so
//  anything drawn after a translucent shell, behind it, would vanish.
// =====================================================================
ctr = [OL / 2, OW / 2, H / 2];

function k(i) = 1 + 1.6 * (1 - es(t, 0.04 * i, 0.04 * i + 0.4));   // scene 1 fly-in factor
if (scene == 1) {                      // parts overview: everything flies in along its assembly axis
    LZ = [0, 0, 105];                  // lid lifted
    PX = [62, 0, 0];                   // Pi out in front of its standoffs
    body_part();
    translate(LZ * k(1)) lid_part(1);
    translate(LZ * k(1) + PX * k(2)) pi_board();
    translate(LZ * k(1) + PX * k(2) + [24, 0, 0] * k(3)) heatsink();
    translate([-52, 0, 0] * k(4)) cam_placeholder();
    translate([0, 0, -30] * k(5)) sd_card();
    translate(LZ * k(1) + [0, -28, 0] * k(6)) rtc_cell();
    translate([-34, 0, 0] * k(7)) { gopro_mount(); m5_nut(); }
    translate([0, 40, 0] * k(8) + [-34, 0, 0]) thumb_screw();
    // USB stick over its lid-top opening, strip label and hang tag beside the case
    translate(LZ * k(1) + [0, 0, 30] * k(12)) usb_stick();
    translate([46, 0, -H + 6] + [30, 0, 0] * k(12)) strip_label();
    translate([OL + 70, OW + 30, 90] + [0, 40, 0] * k(12)) hang_tag();
    // inserts next to their holes
    for (m = cam_mouths) translate(m - [14, 0, 0] * k(9)) rotate(rz2([1, 0, 0])) insert_part(3.6, 4);
    for (m = pi_mouths) translate(m + LZ * k(1) + [14, 0, 0] * k(9)) rotate(rz2([-1, 0, 0])) insert_part(4.6, 5.7);
    for (m = lid_mouths) translate(m + LZ * k(1) - [0, 0, 16] * k(9)) rotate(rz2([0, 0, 1])) insert_part(4.6, 5.7);
    // screws, further out on the same axes
    translate([-26, 0, 0] * k(10)) screws_cam(0, 26);
    translate(LZ * k(1) + PX * k(2)) screws_pi(0, 24);
    translate([0, 0, -26] * k(10)) screws_lid(0, 30);
    // the 200 mm ribbon standing up on the GPIO side, and the 6 mm round former
    translate([0, -78 - 40 * (k(11) - 1), 0]) {
        ribbon_pts([[-35, -40], [-35, 160]]);
        color("Peru") translate([-22, cam_yc - 8, -40]) cylinder(d = 6, h = 90);
    }
}

if (scene == 2) {                      // M2 inserts, body front face down (bosses up)
    about(ctr, [0, 90, 0]) {
        body_part();
        press_inserts(cam_mouths, [1, 0, 0], 3.6, 4, t);
    }
}

if (scene == 3) {                      // M2.5 inserts, lid on its back wall (standoffs up)
    about(ctr, [0, -90, 0]) {
        lid_part(1);
        press_inserts(pi_mouths, [-1, 0, 0], 4.6, 5.7, t);
    }
}

if (scene == 4) {                      // M3 inserts, lid on its top (open side up)
    about(ctr, [180, 0, 0]) {
        lid_part(1);
        for (m = pi_mouths) translate(m) rotate(rz2([-1, 0, 0])) insert_part(4.6, 5.7);
        press_inserts(lid_mouths, [0, 0, 1], 4.6, 5.7, t);
    }
}

if (scene == 5) {                      // window disc into the front pocket
    body_part();
    u = es(t, 0.05, 0.8);
    color([0.75, 0.92, 1.0], 0.55) translate([OL - pocket_dp + (1 - u) * 30, cam_yc, lens_z]) rotate([0, 90, 0]) cylinder(d = window_d, h = window_t);
    if (t < 0.85) arrow([OL + 40, cam_yc, lens_z + 12], [-1, 0, 0], 16);
}

if (scene == 6) {                      // heatsink onto the SoC (Pi on the bench)
    u = es(t, 0.05, 0.8);
    pi_board();
    translate([(1 - u) * 30, 0, 0]) heatsink();
    if (t < 0.85) arrow([pcb_front + 48, cam_yc - 25, pi_z0 + 30], [-1, 0, 0], 16);
}

if (scene == 7) {                      // 22-pin end into the CAM/DISP port nearer the Ethernet jack
    u = es(t, 0.1, 0.7);
    pi_board();
    heatsink();
    translate([(1 - u) * 22, 0, 0]) ribbon_tail(0, 50);
    if (t < 0.75) arrow([mipi_top + 60, cam_yc, z_conn + 8], [-1, 0, 0], 16);
    // "contacts away from the flap": gold arrow pointing down from the contact face
    if (t > 0.3) arrow([mipi_top + 6, cam_yc - 12, z_conn - 1], [0, 0, -1], 14, [0.85, 0.65, 0.0]);
}

if (scene == 8) {                      // Pi into the lid, 4 x M2.5
    u = es(t, 0.0, 0.5);
    inserts_lid();
    pi_group(off = [(1 - u) * 60, 0, 0], tail = true);
    if (t > 0.5) screws_pi(seg(t, 0.52, 0.98));
    lid_part(0.35);
}

if (scene == 9) {                      // RTC cell onto its ring
    u = es(t, 0.05, 0.7);
    inserts_lid();
    pi_group(screws_k = 1, tail = true);
    translate([0, -(1 - u) * 30, 0]) rtc_cell();
    if (t > 0.75) rtc_lead();
    lid_part(0.35);
}

if (scene == 10 || scene == 11) {      // camera: cable end in, slide in from behind, 4 x M2
    tt = scene == 11 ? 1 : t;
    dz = -(1 - es(tt, 0.02, 0.2)) * 18;         // 15-pin end pushed up into the camera connector (from below)
    dx = -(1 - es(tt, 0.25, 0.62)) * 45;        // camera slides in from behind
    gpio_cut() body_part();
    inserts_cam();
    translate([0, 0, E_UP]) { inserts_lid(); pi_group(screws_k = 1); rtc_cell(); }
    camera_at(dx);
    ribbon_pts(resample(loose_path(E_UP, dx, dz)));
    if (tt > 0.62) screws_cam(seg(tt, 0.64, 0.98));
    if (scene == 10 && tt > 0.22 && tt < 0.6) arrow([cam_xb - 75, cut_y - 4, lens_z], [1, 0, 0], 18);
    translate([0, 0, E_UP]) gpio_cut() lid_part(0.25);
}

if (scene == 12) {                     // form the Z over the 6 mm former
    u = es(t, 0.05, 0.85);
    gpio_cut() body_part();
    inserts_cam();
    translate([0, 0, E_UP]) pi_group(screws_k = 1);
    camera_at();
    screws_cam(1);
    ribbon_pts(lerp_pts(resample(loose_path(E_UP)), resample(fold_path(E_UP)), u));
    // the former, working from the camera: at the bottom fold, then at the top fold, then slid out
    zb = fold_zb + E_UP / 2;
    if (t > 0.2 && t < 0.55) color("Peru") translate([x_run2 + rc, cam_yc - 25, zb]) rotate([-90, 0, 0]) cylinder(d = 2 * fold_r, h = 50);
    if (t > 0.55 && t < 0.97) color("Peru") translate([x_run1 + rc, cam_yc - 25 + es(t, 0.85, 0.97) * 60, fold_zt + E_UP]) rotate([-90, 0, 0]) cylinder(d = 2 * fold_r, h = 50);
    translate([0, 0, E_UP]) gpio_cut() lid_part(0.25);
}

if (scene == 13) {                     // lower the lid; the bottom fold rolls down
    E = E_UP * (1 - es(t, 0.05, 0.8));
    gpio_cut() body_part();
    inserts_cam();
    translate([0, 0, E]) pi_group(screws_k = 1);
    camera_at();
    screws_cam(1);
    ribbon_pts(resample(fold_path(E)));
    if (t < 0.8) arrow([OL / 2, cut_y - 30, H + E + 12], [0, 0, -1], 16);
    translate([0, 0, E]) gpio_cut() lid_part(0.25);
}

if (scene == 14) {                     // re-test, torch through the floor vents
    body_part();
    inserts_cam();
    inserts_lid();
    pi_group(screws_k = 1, card = 0);
    rtc_cell();
    camera_at();
    screws_cam(1);
    ribbon_pts(resample(fold_path(0)));
    b = es(t, 0.1, 0.5);
    if (b > 0) color([0.2, 0.2, 0.22]) translate([x_run2 + rc, cam_yc, -75]) cylinder(d = 10, h = 16);
    lid_part(0.3);
    if (b > 0) color([1, 0.95, 0.5], 0.28 * b) translate([x_run2 + rc, cam_yc, -60]) cylinder(d1 = 6, d2 = 26, h = 58);
}

if (scene == 15) {                     // 3 x M3 from underneath
    body_part();
    lid_part(1);
    screws_lid(seg(t, 0.05, 0.95));
}

if (scene == 16) {                     // microSD through the floor slot
    body_part();
    lid_part(1);
    screws_lid(1);
    translate([0, 0, -(1 - es(t, 0.05, 0.8)) * 32]) sd_card();
    if (t < 0.8) arrow([sd_xy[0], sd_xy[1], -48], [0, 0, 1], 14);
}

if (scene == 17) {                     // USB stick through the lid-top opening into the outer USB 3.0 port
    body_part();
    lid_part(1);
    screws_lid(1);
    usb_stick((1 - es(t, 0.05, 0.75)) * 45);
    if (t < 0.75) arrow([usb_m[0], usb_m[1] - 16, H + 34], [0, 0, -1], 14);
}

if (scene == 18) {                     // strip label on the lid top; logo on the GPIO-side wall
    body_part();
    lid_part(1);
    screws_lid(1);
    usb_stick();
    translate([0, 0, (1 - es(t, 0.05, 0.6)) * 30]) strip_label();
    if (t < 0.6) arrow([strip_x, OW / 2 - 40, H + 26], [0, 0, -1], 14);
    // point at the side badge (GPIO wall, y < 0) late in the scene
    if (t > 0.65) arrow([OL / 2, -34, (brand_side_z[0] + brand_side_z[1]) / 2], [0, 1, 0], 18, GREEN_T);
}

if (scene == 19) {                     // GoPro buckle onto the back fingers + M5 thumb screw
    m = es(t, 0.0, 0.4);
    s = es(t, 0.45, 0.95);
    body_part();
    lid_part(1);
    screws_lid(1);
    usb_stick();
    strip_label();
    translate([-(1 - m) * 45, 0, 0]) { gopro_mount(); m5_nut(); }
    if (t > 0.42) translate([0, (1 - s) * 40, 0]) thumb_screw(spin = -s * 720);
}

// arm (post up from the buckle base to a shelf bar), in the hanging pose
module arm_post() {
    p = mount_p;
    color([0.55, 0.57, 0.6]) {
        translate([p[0] - 6, p[1] - 6, p[2] + 26]) cube([12, 12, 130]);
        translate([p[0] - 20, p[1] - 260, p[2] + 156]) cube([40, 520, 20]);
    }
}
module hanging(r = 90) about(mount_p, [0, r, 0]) {
    body_part(); lid_part(1); screws_lid(1); usb_stick(); strip_label();
    gopro_mount(); m5_nut(); thumb_screw();
}

if (scene == 20) {                     // swing lens-down (case hangs plumb under the bolt), pull back to the tray
    hanging(90 * es(t, 0.02, 0.45));
    p = mount_p;
    a = es(t, 0.4, 0.6);
    if (a > 0) arm_post();
    // tray ~35 cm below the lens with seedlings
    tz = -(OL - p[0]) + p[2] - 350;
    f = es(t, 0.5, 0.8);
    if (f > 0) translate([p[0] + (lens_z - p[2]) - 250, p[1] - 150, tz]) {
        color([0.20, 0.20, 0.20], f) cube([500, 300, 40]);
        for (i = [0 : 7], j = [0 : 4]) translate([30 + i * 62, 30 + j * 60, 40]) {
            color([0.35, 0.25, 0.15], f) cylinder(d = 40, h = 2);
            color([0.25, 0.65 + 0.04 * ((i + j) % 3), 0.25], f) translate([0, 0, 2]) {
                cylinder(d = 2, h = 18 + 4 * ((i * 3 + j) % 4));
                translate([0, 0, 18 + 4 * ((i * 3 + j) % 4)]) scale([1.6, 0.8, 0.35]) sphere(d = 14);
            }
        }
    }
}

if (scene == 21) {                     // hang tag on the arm (cable tie through its d 5 hole)
    p = mount_p;
    hanging(90);
    arm_post();
    u = es(t, 0.05, 0.6);
    hz = p[2] + 105;                   // tie height on the post
    translate([0, -(1 - u) * 60, 0]) translate([p[0], p[1] - 8.5, hz]) hang_tag();
    // cable tie: a thin loop round the post, through the hole
    if (t > 0.6) color([0.1, 0.1, 0.1]) translate([p[0], p[1], hz])
        difference() { cube([15, 18, 1.6], center = true); cube([13, 13, 3], center = true); }
    if (t < 0.6) arrow([p[0] + 40, p[1] - 70, hz - 40], [0, 1, 0], 16);
}
