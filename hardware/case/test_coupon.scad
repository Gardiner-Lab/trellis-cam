// =====================================================================
//  Trellis Cam -- fit-test coupon (~1 h at conservative PETG speeds, ~9 g)
//  Print this before the 4-6 h case print to check, on YOUR printer and
//  filament, every tolerance-critical feature of trellis_case.scad, in the
//  SAME orientation and layer direction as on the real parts:
//
//   A  lens bore + 45 deg cone + window pocket on the bed (body front face)
//   B  2x M2 insert bosses  d5.5, hole 3.2 x 5.0, vertical   (camera bosses)
//   C  M3 insert block      7 x 8, hole 4.0 x 6.7, vertical  (lid screw blocks)
//   D  M2.5 insert standoff d7 teardrop, hole 4.0 x 6.7, HORIZONTAL (Pi standoffs)
//   E  M3 clearance d3.4, pin hole d2.2 + cone, LED hole d2.5,
//      microSD slot 3 x 13 (13 mm bridge), through a 2 mm vertical wall (floor)
//   F  2 GoPro fingers 3.0 thick, 3.2 gap, M5 hole d5.2, flat edge on the bed
//
//  It is a scaled-down copy of the body: built in the body's "in use"
//  coordinates and turned front face down exactly like body.stl.
//  Values are copied from trellis_case.scad; keep them in sync if you
//  change them there.
//
//  openscad -o test_coupon.stl test_coupon.scad
//  openscad -o test_coupon.stl -D 'cam_variant="standard"' test_coupon.scad
// =====================================================================

cam_variant = "wide";       // [standard, wide]  lens bore size (prototype = wide)

// --- copied from trellis_case.scad ---
m2_insert_d  = 3.2;   m2_insert_depth  = 5.0;
m25_insert_d = 4.0;   m25_insert_depth = 6.7;
m3_insert_d  = 4.0;   m3_insert_depth  = 6.7;
m3_clear_d   = 3.4;
prong_t = 3.0;  prong_gap = 3.2;  prong_r = 7.5;
mount_hole_d = 5.2;  mount_hole_h = 9;
floor_t = 2.0;  front_t = 3.0;
window_d = 15;  window_t = 1.0;
boss_d = 5.5;               // camera boss (cam_fix = "insert")
so_d = 7;                   // Pi standoff (pi_fix = "insert")
blk_w = 7;  blk_l = 8;      // lid screw block
nose_d = cam_variant == "wide" ? 8.0 : 7.0;
boss_len = cam_variant == "wide" ? 7.0 : 5.68;   // from the main model's echo

$fn = 48;
eps = 0.01;

// --- coupon size (in-use coords: X = toward the lens, Y across, Z up) ---
OL = 24;  W = 44;  H = 30;
front_in = OL - front_t;
lens = [12, 18];            // [y, z]
pocket_dp = window_t + 0.2;

module teardrop_x(d, h) {   // as in trellis_case.scad
    rotate([0,90,0]) linear_extrude(h) hull() {
        circle(d=d);
        translate([-d/2*sqrt(2), 0]) rotate(45) square(eps, center=true);
    }
}
// Standoff standing on the floor (axis +Z in use = horizontal in print),
// teardrop point toward +X (= toward the bed in print)
module teardrop_z(d, h) {
    linear_extrude(h) hull() {
        circle(d=d);
        translate([d/2*sqrt(2), 0]) rotate(45) square(eps, center=true);
    }
}
module finger_2d() {        // bottom_finger_2d() from trellis_case.scad
    difference() {
        hull() {
            translate([-prong_r, -eps]) square([2*prong_r, 0.6]);
            translate([0, -mount_hole_h]) circle(r=prong_r);
            translate([prong_r - eps, -mount_hole_h - (sqrt(2)-1)*prong_r]) square(eps);
        }
        translate([0, -mount_hole_h]) circle(d=mount_hole_d);
    }
}
module prongs(n) {
    tot = n*prong_t + (n-1)*prong_gap;
    for (i = [0:n-1])
        translate([0, -tot/2 + i*(prong_t + prong_gap) + prong_t, 0])
            rotate([90,0,0]) linear_extrude(prong_t) children();
}

module coupon() {
    ap_min = nose_d/2 + 0.5;
    pocket_r = window_d/2 + 0.2;
    ap_out = pocket_r - 0.8;
    intersection() {
        translate([-1, -50, -50]) cube([OL + 1, W + 100, H + 100]);
        difference() {
            union() {
                cube([OL, W, floor_t]);                                   // E: floor
                translate([front_in, 0, 0]) cube([front_t, W, H]);        // A: front wall
                for (z = [12, 24.5])                                      // B: camera bosses
                    translate([front_in - boss_len, 26, z]) rotate([0,90,0]) cylinder(d=boss_d, h=boss_len + eps);
                translate([front_in - blk_l, 33, 14]) cube([blk_l + eps, blk_w, 8]);  // C: M3 block
                translate([8, 37, floor_t - eps]) teardrop_z(so_d, 8 + eps);         // D: Pi standoff
                translate([OL - prong_r + 0.3, lens[0], eps])                         // F: fingers
                    prongs(2) finger_2d();
            }
            // A: bore, 45 deg cone, window pocket
            translate([front_in - 1, lens[0], lens[1]]) rotate([0,90,0]) cylinder(r=ap_min, h=front_t + 2);
            translate([OL - pocket_dp - (ap_out - ap_min), lens[0], lens[1]]) rotate([0,90,0])
                cylinder(r1=ap_min, r2=ap_out, h=ap_out - ap_min + eps);
            translate([OL - pocket_dp, lens[0], lens[1]]) rotate([0,90,0]) cylinder(r=pocket_r, h=pocket_dp + 1);
            // B: M2 insert holes
            for (z = [12, 24.5])
                translate([front_in - boss_len - eps, 26, z]) rotate([0,90,0]) cylinder(d=m2_insert_d, h=m2_insert_depth);
            // C: M3 insert hole (opens upward in print, like the lid blocks)
            translate([front_in - blk_l - eps, 36.5, 18]) rotate([0,90,0]) cylinder(d=m3_insert_d, h=m3_insert_depth);
            // D: M2.5 insert hole, horizontal in print
            translate([8, 37, floor_t + 8 - m25_insert_depth]) cylinder(d=m25_insert_d, h=m25_insert_depth + 1);
            // E: floor holes
            translate([4, 26, -1]) cylinder(d=m3_clear_d, h=floor_t + 2);
            translate([10, 26, -1]) cylinder(d=2.2, h=floor_t + 2);
            translate([10, 26, -eps]) cylinder(d1=4.5, d2=2.2, h=1.1);
            translate([16, 26, -1]) cylinder(d=2.5, h=floor_t + 2);
            translate([3, 5.5, -1]) cube([3.0, 13, floor_t + 2]);            // microSD slot
        }
    }
}

// print orientation: front face on the bed (same transform as body.stl)
translate([0, 0, OL]) rotate([0, 90, 0]) coupon();
